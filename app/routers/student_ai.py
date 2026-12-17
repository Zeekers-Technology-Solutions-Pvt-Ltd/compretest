"""Student AI Practice -- self-registered students generate NEET practice
questions for themselves.

    GET    /student/ai/options                 subjects, chapters, difficulty guide, quota
    POST   /student/ai/generate                generate questions (subject / chapter / difficulty / count)
    GET    /student/ai/questions               history, filter by difficulty/subject/chapter/status
    POST   /student/ai/questions/{id}/answer   answer (or reveal) -> correctness + explanation
    POST   /student/ai/questions/{id}/report   flag a question as wrong/unclear
    DELETE /student/ai/questions/{id}          remove a question from my practice set
    GET    /student/ai/stats                   accuracy by difficulty/subject/likelihood + weak chapters + time taken
    POST   /student/ai/quiz-sessions           save a submitted timed self-quiz (score, counts, time used)
    GET    /student/ai/quiz-sessions           my past timed quizzes, newest first
    GET    /student/ai/export                  print-ready PDF / Word question paper (same builder as the admin paper export)

Every question carries:
  difficulty        easy   = basics straight from the syllabus
                    medium = syllabus concepts, twisted/switched
                    hard   = toughest, may go beyond the syllabus
  exam_likelihood   0-100 estimate of how likely it is to appear in NEET-UG
  answer_confidence 0-100 confidence that the keyed answer is right

The correct option and explanation are only returned after the student
answers (or asks to reveal), so a fresh question never leaks its answer.

Access: any student account. Set STUDENT_AI_ALLOW_ORG_STUDENTS=false to limit it
to self-registered (non-organization) students only.
Daily cap: STUDENT_AI_DAILY_LIMIT questions per rolling 24h (default 30).
"""
import logging
import os
import re
from datetime import timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database import get_db
from app.models.quiz import now_ist
from app.models.student_ai import StudentAIAnswer, StudentAIBatch, StudentAIQuestion, StudentAIQuizSession, StudentAIWritten
from app.models.user import User, UserRole
from app.schemas.student_ai import (
    DISCLAIMER,
    QuotaOut,
    StudentAIAnswerRequest,
    StudentAIAnswerResult,
    StudentAIGenerateRequest,
    StudentAIGenerateResponse,
    StudentAIQuestionOut,
    StudentAIQuizSessionCreate,
    StudentAIQuizSessionDetail,
    StudentAIQuizSessionOut,
)
from app.services import paper_export
from app.services.neet_syllabus import (
    DIFFICULTY_GUIDE,
    NEET_SYLLABUS,
    canonical_chapter,
    canonical_subject,
)
from app.services.student_ai_generator import generate_student_questions, likelihood_label
from app.services.student_insights import _norm

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/student/ai", tags=["Student AI Practice"])

DAILY_LIMIT = int(os.getenv("STUDENT_AI_DAILY_LIMIT", "30"))
ALLOW_ORG_STUDENTS = os.getenv("STUDENT_AI_ALLOW_ORG_STUDENTS", "true").strip().lower() in ("1", "true", "yes")
GENERATING_HOLD_MINUTES = 10   # a "generating" batch older than this is treated as crashed, not as reserved quota
MAX_WEAK_CHAPTERS = 5
WEAK_ACCURACY_BELOW = 50.0
WEAK_MIN_ATTEMPTS = 3
MAX_EXPORT_QUESTIONS = 200
MAX_REPEAT_HISTORY = 500       # earlier questions (per subject) checked for repeats on each generate
TIME_OUTLIER_SECONDS = 600     # an answer that took longer than this (card left open) is ignored in time averages
NEET_MARKS_CORRECT = 4.0
NEET_MARKS_WRONG = 1.0


async def get_student_ai_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.STUDENT:
        raise HTTPException(403, "Student AI practice is only available to student accounts")
    if current_user.organization_id is not None and not ALLOW_ORG_STUDENTS:
        raise HTTPException(403, "Student AI practice is available to self-registered students")
    return current_user


# ── helpers ────────────────────────────────────────────────

async def _quota(db: AsyncSession, user_id: int) -> QuotaOut:
    """Questions used in the rolling last 24h. A batch that is still
    generating counts what it asked for (so two quick clicks can't both
    slip under the cap); a finished one counts what it actually produced."""
    now = now_ist()
    since = now - timedelta(hours=24)
    fresh = now - timedelta(minutes=GENERATING_HOLD_MINUTES)
    pending_mcq = (await db.execute(
        select(func.coalesce(func.sum(StudentAIBatch.requested_count), 0))
        .where(
            StudentAIBatch.user_id == user_id,
            StudentAIBatch.status == "generating",
            StudentAIBatch.created_at >= fresh,
        )
    )).scalar() or 0
    existing_mcq = (await db.execute(
        select(func.count(StudentAIQuestion.id))
        .where(StudentAIQuestion.user_id == user_id, StudentAIQuestion.created_at >= since)
    )).scalar() or 0
    used_mcq = int(existing_mcq) + int(pending_mcq)
    used_written = (await db.execute(
        select(func.count(StudentAIWritten.id))
        .where(StudentAIWritten.user_id == user_id, StudentAIWritten.created_at >= since)
    )).scalar() or 0
    used = int(used_mcq) + int(used_written)
    return QuotaOut(daily_limit=DAILY_LIMIT, used=used, remaining=max(0, DAILY_LIMIT - used))


def _to_out(q: StudentAIQuestion, answer: Optional[StudentAIAnswer]) -> StudentAIQuestionOut:
    revealed = answer is not None
    attempted = revealed and answer.selected_option is not None
    return StudentAIQuestionOut(
        id=q.id,
        subject=q.subject,
        chapter=q.chapter,
        difficulty=q.difficulty,
        text=q.text,
        options=list(q.options or []),
        exam_likelihood=q.exam_likelihood,
        likelihood_label=likelihood_label(q.exam_likelihood),
        likelihood_basis=q.likelihood_basis,
        answer_confidence=q.answer_confidence,
        syllabus_status=q.syllabus_status,
        verified=q.verified,
        reported=q.reported,
        repeat_count=q.repeat_count or 0,
        repeat_of_id=q.repeat_of_id,
        attempted=attempted,
        revealed=revealed,
        last_correct=answer.is_correct if attempted else None,
        correct_option=q.correct_option if revealed else None,
        explanation=q.explanation if revealed else None,
        created_at=q.created_at,
    )


def _match_catalog_chapter(subject: str, name: str) -> Optional[str]:
    n = _norm(name)
    if not n:
        return None
    for chapter in NEET_SYLLABUS[subject]:
        k = _norm(chapter)
        if n == k or (len(n) >= 8 and (n in k or k in n)):
            return chapter
    return None


async def _load_owned_question(db: AsyncSession, question_id: int, user: User) -> StudentAIQuestion:
    q = (await db.execute(
        select(StudentAIQuestion).where(StudentAIQuestion.id == question_id, StudentAIQuestion.user_id == user.id)
    )).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    return q


def _latest_answer_subquery(user_id: int):
    return (
        select(func.max(StudentAIAnswer.id).label("aid"), StudentAIAnswer.question_id.label("qid"))
        .where(StudentAIAnswer.user_id == user_id)
        .group_by(StudentAIAnswer.question_id)
        .subquery()
    )


def _avg(values: List[float]) -> Optional[float]:
    return round(sum(values) / len(values), 1) if values else None


def _time_stats(timed: List[tuple]) -> Optional[Dict[str, Any]]:
    """`timed` = [(question, is_correct, seconds)] for each question's latest
    real answer. Returns the 'how long do I take' breakdown, or None when no
    answer has a usable time yet."""
    if not timed:
        return None

    def group(key_fn) -> Dict[Any, List[tuple]]:
        g: Dict[Any, List[tuple]] = {}
        for q, ok, secs in timed:
            g.setdefault(key_fn(q), []).append((ok, secs))
        return g

    def rows(g: Dict[Any, List[tuple]]) -> List[Dict[str, Any]]:
        return [
            {
                "key": k,
                "attempted": len(v),
                "avg_seconds": _avg([s for _, s in v]),
                "accuracy": round(sum(1 for ok, _ in v if ok) / len(v) * 100, 1),
            }
            for k, v in g.items()
        ]

    by_diff = {r["key"]: r for r in rows(group(lambda q: q.difficulty))}
    by_subject = sorted(rows(group(lambda q: q.subject)), key=lambda r: r["key"])
    slowest = [
        {"subject": r["key"][0], "chapter": r["key"][1], "attempted": r["attempted"],
         "avg_seconds": r["avg_seconds"], "accuracy": r["accuracy"]}
        for r in rows(group(lambda q: (q.subject, q.chapter)))
        if r["attempted"] >= WEAK_MIN_ATTEMPTS
    ]
    slowest.sort(key=lambda r: -r["avg_seconds"])

    return {
        "tracked": len(timed),
        "avg_seconds": _avg([s for _, _, s in timed]),
        "avg_correct_seconds": _avg([s for _, ok, s in timed if ok]),
        "avg_wrong_seconds": _avg([s for _, ok, s in timed if not ok]),
        "by_difficulty": [
            {"level": lvl, "attempted": by_diff[lvl]["attempted"], "avg_seconds": by_diff[lvl]["avg_seconds"]}
            for lvl in ("easy", "medium", "hard") if lvl in by_diff
        ],
        "by_subject": [
            {"subject": r["key"], "attempted": r["attempted"], "avg_seconds": r["avg_seconds"]} for r in by_subject
        ],
        "slowest_chapters": slowest[:5],
    }


async def _compute_stats(db: AsyncSession, user_id: int) -> Dict[str, Any]:
    """Uses each question's LATEST real answer (a "reveal" is not an attempt)."""
    rows = (await db.execute(
        select(StudentAIAnswer, StudentAIQuestion)
        .join(StudentAIQuestion, StudentAIQuestion.id == StudentAIAnswer.question_id)
        .where(StudentAIAnswer.user_id == user_id, StudentAIAnswer.selected_option.isnot(None))
        .order_by(StudentAIAnswer.id)
    )).all()
    latest: Dict[int, Any] = {}
    for answer, q in rows:
        latest[q.id] = (answer, q)

    def acc(b: Dict[str, int]) -> Optional[float]:
        return round(b["correct"] / b["attempted"] * 100, 1) if b["attempted"] else None

    def tally(groups: Dict[str, Dict[str, int]], key: str, ok: bool) -> None:
        b = groups.setdefault(key, {"attempted": 0, "correct": 0})
        b["attempted"] += 1
        b["correct"] += 1 if ok else 0

    by_diff: Dict[str, Dict[str, int]] = {}
    by_subject: Dict[str, Dict[str, int]] = {}
    by_likelihood: Dict[str, Dict[str, int]] = {}
    by_chapter: Dict[tuple, Dict[str, int]] = {}
    overall = {"attempted": 0, "correct": 0}
    timed: List[tuple] = []
    for answer, q in latest.values():
        ok = bool(answer.is_correct)
        if answer.seconds is not None and 0 < answer.seconds <= TIME_OUTLIER_SECONDS:
            timed.append((q, ok, float(answer.seconds)))
        tally(by_diff, q.difficulty, ok)
        tally(by_subject, q.subject, ok)
        tally(by_likelihood, likelihood_label(q.exam_likelihood), ok)
        b = by_chapter.setdefault((q.subject, q.chapter), {"attempted": 0, "correct": 0})
        b["attempted"] += 1
        b["correct"] += 1 if ok else 0
        overall["attempted"] += 1
        overall["correct"] += 1 if ok else 0

    weak = [
        {"subject": s, "chapter": c, "attempted": b["attempted"], "accuracy": acc(b)}
        for (s, c), b in by_chapter.items()
        if b["attempted"] >= WEAK_MIN_ATTEMPTS and (acc(b) or 0) < WEAK_ACCURACY_BELOW
    ]
    weak.sort(key=lambda w: w["accuracy"])

    generated_mcq = (await db.execute(
        select(func.count(StudentAIQuestion.id)).where(StudentAIQuestion.user_id == user_id)
    )).scalar() or 0
    written_rows = (await db.execute(
        select(StudentAIWritten).where(StudentAIWritten.user_id == user_id)
    )).scalars().all()
    generated = int(generated_mcq) + len(written_rows)
    for w in written_rows:
        if w.answered_at is not None:
            ok = w.verdict == "correct"
            tally(by_diff, w.difficulty, ok)
            b = by_chapter.setdefault((w.exam or "General", w.topic or "General"), {"attempted": 0, "correct": 0})
            b["attempted"] += 1
            b["correct"] += 1 if ok else 0
            overall["attempted"] += 1
            overall["correct"] += 1 if ok else 0
            if w.seconds is not None and 0 < w.seconds <= TIME_OUTLIER_SECONDS:
                w_obj = type("WTopic", (), {"subject": w.exam or "General", "chapter": w.topic or "General"})()
                timed.append((w_obj, ok, float(w.seconds)))

    return {
        "generated": int(generated),
        "overall": {**overall, "accuracy": acc(overall)},
        "by_difficulty": [
            {"level": lvl, **by_diff[lvl], "accuracy": acc(by_diff[lvl])} for lvl in ("easy", "medium", "hard") if lvl in by_diff
        ],
        "by_subject": [{"subject": s, **b, "accuracy": acc(b)} for s, b in sorted(by_subject.items())],
        # Accuracy on questions likely to be asked vs. unlikely ones: "High"
        # is what matters most for marks.
        "by_exam_likelihood": [
            {"label": lbl, **by_likelihood[lbl], "accuracy": acc(by_likelihood[lbl])} for lbl in ("High", "Medium", "Low") if lbl in by_likelihood
        ],
        "weak_chapters": weak[:10],
        "time": _time_stats(timed),
    }


async def _weak_chapters(db: AsyncSession, user: User, subject: str) -> List[str]:
    """Chapters of `subject` this student is weakest in, from (a) their quiz
    history (student_insights) and (b) earlier AI practice. Best-effort:
    any failure just means "no weak areas known"."""
    found: List[str] = []

    def add(name: Optional[str]) -> None:
        ch = _match_catalog_chapter(subject, name or "")
        if ch and ch not in found:
            found.append(ch)

    try:
        stats = await _compute_stats(db, user.id)
        for w in stats["weak_chapters"]:
            if w["subject"] == subject:
                add(w["chapter"])
    except Exception:  # noqa: BLE001
        logger.exception("student-ai: weak chapters from AI practice failed")

    try:
        from app.services.student_insights import analyze, load_all_records
        records, attempts, names = await load_all_records(db, user.id)
        if records:
            for c in analyze(records, attempts, names)["weak_chapters"]:
                add(c["chapter"])
    except Exception:  # noqa: BLE001
        logger.exception("student-ai: weak chapters from quiz history failed")

    return found[:MAX_WEAK_CHAPTERS]


# ── routes ─────────────────────────────────────────────────

@router.get("/options")
async def get_options(db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    quota = await _quota(db, user.id)
    return {
        "exam": "NEET-UG",
        "exams": [
            {"value": "NEET-UG", "label": "NEET-UG", "has_syllabus": True},
            {"value": "JEE Main", "label": "JEE Main", "has_syllabus": False},
            {"value": "JEE Advanced", "label": "JEE Advanced", "has_syllabus": False},
            {"value": "TNPSC", "label": "TNPSC", "has_syllabus": False},
            {"value": "UPSC", "label": "UPSC", "has_syllabus": False},
            {"value": "SSC", "label": "SSC", "has_syllabus": False},
            {"value": "GATE", "label": "GATE", "has_syllabus": False},
            {"value": "CAT", "label": "CAT", "has_syllabus": False},
            {"value": "General practice", "label": "Any other exam or subject", "has_syllabus": False},
        ],
        "subjects": [{"name": s, "chapters": chapters} for s, chapters in NEET_SYLLABUS.items()],
        "difficulties": [
            {"level": lvl, "label": g["label"], "description": g["summary"]} for lvl, g in DIFFICULTY_GUIDE.items()
        ],
        "max_per_request": 10,
        "quota": quota.model_dump(),
        "disclaimer": DISCLAIMER,
    }


@router.post("/generate", response_model=StudentAIGenerateResponse, status_code=201)
async def generate(
    data: StudentAIGenerateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    notes: List[str] = []
    chapter: Optional[str] = None
    exam_name = (data.exam or "NEET-UG").strip()
    if exam_name != "NEET-UG" and not (data.custom_topic and data.custom_topic.strip()):
        raise HTTPException(400, f"Enter a topic for {exam_name}. Only NEET-UG has a built-in syllabus.")
    if data.custom_topic and data.custom_topic.strip():
        subject = canonical_subject(data.subject) or "General"
        chapter = data.custom_topic.strip()
        chapters = [chapter]
        notes.append(f"Custom topic focus: {chapter}.")
    else:
        subject = canonical_subject(data.subject)
        if subject is None:
            raise HTTPException(400, f"Unknown subject. Choose one of: {', '.join(NEET_SYLLABUS)}")
        if data.chapter:
            chapter = canonical_chapter(subject, data.chapter)
            if chapter is None:
                raise HTTPException(400, f"'{data.chapter}' is not a {subject} chapter. See GET /student/ai/options")
            chapters = [chapter]
        else:
            chapters = list(NEET_SYLLABUS[subject])
            if data.focus_weak_areas:
                weak = await _weak_chapters(db, user, subject)
                if weak:
                    chapters = weak
                    notes.append("Focused on your weak chapters: " + ", ".join(weak) + ".")
                else:
                    notes.append("No weak chapters found yet, so questions cover the whole subject.")

    quota = await _quota(db, user.id)
    if data.count > quota.remaining:
        raise HTTPException(
            429,
            f"Daily limit reached: you can generate {quota.remaining} more question(s) "
            f"(limit {quota.daily_limit} per 24 hours).",
        )

    # Reserve the quota up front (status="generating" counts what was asked for).
    batch = StudentAIBatch(
        user_id=user.id,
        subject=subject,
        chapter=chapter,
        difficulty=data.difficulty,
        focus_weak_areas=data.focus_weak_areas and chapter is None,
        requested_count=data.count,
        status="generating",
    )
    db.add(batch)
    await db.commit()
    await db.refresh(batch)

    recent_texts = (await db.execute(
        select(StudentAIQuestion.text)
        .where(StudentAIQuestion.user_id == user.id, StudentAIQuestion.subject == subject)
        .order_by(StudentAIQuestion.id.desc())
        .limit(25)
    )).scalars().all()

    # The student's whole history for this subject (newest first, capped),
    # so a repeat is caught even if it is far older than the prompt's
    # "already seen" list -- see find_repeat() in student_ai_generator.py.
    history_rows = (await db.execute(
        select(StudentAIQuestion.id, StudentAIQuestion.text, StudentAIQuestion.options)
        .where(StudentAIQuestion.user_id == user.id, StudentAIQuestion.subject == subject)
        .order_by(StudentAIQuestion.id.desc())
        .limit(MAX_REPEAT_HISTORY)
    )).all()
    existing = [{"id": r.id, "text": r.text, "options": list(r.options or [])} for r in history_rows]
    repeat_hits: Dict[int, int] = {}

    try:
        items, dropped, gen_notes = await generate_student_questions(
            db,
            exam=exam_name,
            subject=subject,
            chapters=chapters,
            difficulty=data.difficulty,
            count=data.count,
            avoid_texts=list(recent_texts),
            existing=existing,
            avoid_repeats=data.avoid_repeats,
            repeat_hits=repeat_hits,
        )
    except RuntimeError as exc:
        batch.status = "failed"
        batch.error_message = str(exc)
        await db.commit()
        raise HTTPException(502, str(exc))

    # Every time the AI wrote an earlier question again (skipped or kept)
    # counts against that earlier question.
    for qid, n in repeat_hits.items():
        await db.execute(
            update(StudentAIQuestion)
            .where(StudentAIQuestion.id == qid, StudentAIQuestion.user_id == user.id)
            .values(repeat_count=StudentAIQuestion.repeat_count + n)
        )

    notes.extend(gen_notes)
    saved: List[StudentAIQuestion] = []
    for item in items:
        q = StudentAIQuestion(user_id=user.id, batch_id=batch.id, **item)
        db.add(q)
        saved.append(q)

    batch.generated_count = len(saved)
    batch.dropped_count = dropped
    if not saved:
        batch.status = "failed"
        batch.error_message = "No question passed the quality checks"
    elif len(saved) < data.count:
        batch.status = "partial"
    else:
        batch.status = "completed"
    await db.commit()
    for q in saved:
        await db.refresh(q)

    if not saved:
        if repeat_hits:
            raise HTTPException(
                409,
                "The AI only came up with questions you already have (their repeat counts were updated). "
                "Try another chapter or difficulty, or turn off 'Avoid repeated questions'.",
            )
        raise HTTPException(502, "The AI could not produce a reliable question this time. Please try again.")

    return StudentAIGenerateResponse(
        batch_id=batch.id,
        requested_count=data.count,
        generated_count=len(saved),
        dropped_count=dropped,
        questions=[_to_out(q, None) for q in saved],
        quota=await _quota(db, user.id),
        notes=notes,
    )


@router.get("/questions", response_model=List[StudentAIQuestionOut])
async def list_questions(
    difficulty: Optional[str] = Query(default=None, pattern="^(easy|medium|hard)$"),
    subject: Optional[str] = None,
    chapter: Optional[str] = None,
    status: str = Query(default="all", pattern="^(all|unattempted|attempted|correct|wrong)$"),
    date: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Only questions created on this day (YYYY-MM-DD)"),
    repeats: Optional[str] = Query(default=None, pattern="^repeated$", description="'repeated' = only questions the AI wrote more than once (or that are themselves a repeat)"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    latest = _latest_answer_subquery(user.id)
    stmt = (
        select(StudentAIQuestion, StudentAIAnswer)
        .outerjoin(latest, latest.c.qid == StudentAIQuestion.id)
        .outerjoin(StudentAIAnswer, StudentAIAnswer.id == latest.c.aid)
        .where(StudentAIQuestion.user_id == user.id)
    )
    if date:
        from datetime import datetime as _dt, timedelta as _td
        _day = _dt.strptime(date, "%Y-%m-%d")
        stmt = stmt.where(StudentAIQuestion.created_at >= _day, StudentAIQuestion.created_at < _day + _td(days=1))
    if difficulty:
        stmt = stmt.where(StudentAIQuestion.difficulty == difficulty)
    if subject:
        stmt = stmt.where(StudentAIQuestion.subject == subject)
    if chapter:
        stmt = stmt.where(StudentAIQuestion.chapter == chapter)
    if repeats == "repeated":
        stmt = stmt.where(or_(StudentAIQuestion.repeat_count > 0, StudentAIQuestion.repeat_of_id.isnot(None)))
    if status == "unattempted":
        stmt = stmt.where(StudentAIAnswer.id.is_(None))
    elif status == "attempted":
        stmt = stmt.where(StudentAIAnswer.selected_option.isnot(None))
    elif status == "correct":
        stmt = stmt.where(StudentAIAnswer.selected_option.isnot(None), StudentAIAnswer.is_correct.is_(True))
    elif status == "wrong":
        stmt = stmt.where(StudentAIAnswer.selected_option.isnot(None), StudentAIAnswer.is_correct.is_(False))

    rows = (await db.execute(
        stmt.order_by(StudentAIQuestion.id.desc()).limit(limit).offset(offset)
    )).all()
    return [_to_out(q, a) for q, a in rows]


@router.post("/questions/{question_id}/answer", response_model=StudentAIAnswerResult)
async def answer_question(
    question_id: int,
    data: StudentAIAnswerRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    q = await _load_owned_question(db, question_id, user)
    if data.selected_option is not None and data.selected_option >= len(q.options or []):
        raise HTTPException(400, "selected_option is not a valid option index")

    is_correct = data.selected_option is not None and data.selected_option == q.correct_option
    previous = (await db.execute(
        select(func.count(StudentAIAnswer.id)).where(
            StudentAIAnswer.question_id == q.id,
            StudentAIAnswer.user_id == user.id,
            StudentAIAnswer.selected_option.isnot(None),
        )
    )).scalar() or 0

    db.add(StudentAIAnswer(
        question_id=q.id,
        user_id=user.id,
        selected_option=data.selected_option,
        is_correct=is_correct,
        seconds=data.seconds,
    ))
    await db.commit()

    return StudentAIAnswerResult(
        question_id=q.id,
        selected_option=data.selected_option,
        is_correct=is_correct,
        correct_option=q.correct_option,
        explanation=q.explanation,
        exam_likelihood=q.exam_likelihood,
        answer_confidence=q.answer_confidence,
        attempt_number=int(previous) + (1 if data.selected_option is not None else 0),
    )


@router.post("/questions/{question_id}/report", status_code=204)
async def report_question(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    q = await _load_owned_question(db, question_id, user)
    q.reported = True
    await db.commit()


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    q = await _load_owned_question(db, question_id, user)
    await db.delete(q)   # answers go with it (ON DELETE CASCADE)
    await db.commit()


def _session_out(s: StudentAIQuizSession) -> StudentAIQuizSessionOut:
    attempted = s.correct_count + s.wrong_count
    return StudentAIQuizSessionOut(
        id=s.id,
        created_at=s.created_at,
        question_count=s.question_count,
        correct_count=s.correct_count,
        wrong_count=s.wrong_count,
        skipped_count=s.skipped_count,
        negative_marking=s.negative_marking,
        score=s.score,
        max_score=s.max_score,
        accuracy=round(s.correct_count / attempted * 100, 1) if attempted else None,
        time_limit_seconds=s.time_limit_seconds,
        time_used_seconds=s.time_used_seconds,
        avg_seconds_per_question=round(s.time_used_seconds / s.question_count, 1) if s.question_count else None,
    )


@router.post("/quiz-sessions", response_model=StudentAIQuizSessionOut, status_code=201)
async def create_quiz_session(
    data: StudentAIQuizSessionCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    """Saves the summary of a submitted timed self-quiz (score, counts, time
    used) so past quizzes can be reviewed. The per-question answers are saved
    separately through POST /questions/{id}/answer; correctness and score
    are recomputed here from the stored answer keys."""
    ids = [i.question_id for i in data.items]
    if len(set(ids)) != len(ids):
        raise HTTPException(400, "A question can appear only once in a quiz")

    rows = (await db.execute(
        select(StudentAIQuestion.id, StudentAIQuestion.correct_option, StudentAIQuestion.options)
        .where(StudentAIQuestion.user_id == user.id, StudentAIQuestion.id.in_(ids))
    )).all()
    keys = {r.id: r for r in rows}
    if len(keys) != len(ids):
        raise HTTPException(404, "One or more questions were not found")

    correct = wrong = skipped = 0
    details: List[Dict[str, Any]] = []
    for item in data.items:
        r = keys[item.question_id]
        if item.selected_option is not None and item.selected_option >= len(r.options or []):
            raise HTTPException(400, "selected_option is not a valid option index")
        if item.selected_option is None:
            skipped += 1
            ok = False
        elif item.selected_option == r.correct_option:
            correct += 1
            ok = True
        else:
            wrong += 1
            ok = False
        details.append({
            "question_id": item.question_id,
            "selected_option": item.selected_option,
            "is_correct": ok,
            "seconds": item.seconds,
        })

    score = correct * NEET_MARKS_CORRECT - (wrong * NEET_MARKS_WRONG if data.negative_marking else 0.0)
    session = StudentAIQuizSession(
        user_id=user.id,
        question_count=len(data.items),
        correct_count=correct,
        wrong_count=wrong,
        skipped_count=skipped,
        negative_marking=data.negative_marking,
        score=score,
        max_score=len(data.items) * NEET_MARKS_CORRECT,
        time_limit_seconds=data.time_limit_seconds,
        time_used_seconds=data.time_used_seconds,
        details=details,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return _session_out(session)


@router.get("/quiz-sessions", response_model=List[StudentAIQuizSessionOut])
async def list_quiz_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    rows = (await db.execute(
        select(StudentAIQuizSession)
        .where(StudentAIQuizSession.user_id == user.id)
        .order_by(StudentAIQuizSession.id.desc())
        .limit(limit)
        .offset(offset)
    )).scalars().all()
    return [_session_out(s) for s in rows]


@router.get("/quiz-sessions/{session_id}", response_model=StudentAIQuizSessionDetail)
async def get_quiz_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    """One past quiz with its questions, the student's answers, the keys and
    the time spent on each -- for reviewing a finished quiz."""
    s = (await db.execute(
        select(StudentAIQuizSession).where(StudentAIQuizSession.id == session_id, StudentAIQuizSession.user_id == user.id)
    )).scalar_one_or_none()
    if not s:
        raise HTTPException(404, "Quiz not found")

    details = list(s.details or [])
    qids = [d["question_id"] for d in details]
    questions = {}
    if qids:
        questions = {
            q.id: q for q in (await db.execute(
                select(StudentAIQuestion).where(StudentAIQuestion.user_id == user.id, StudentAIQuestion.id.in_(qids))
            )).scalars().all()
        }

    items = []
    for d in details:
        q = questions.get(d["question_id"])
        if q is None:
            continue      # the student removed it from their practice set afterwards
        items.append({
            "question_id": q.id,
            "subject": q.subject,
            "chapter": q.chapter,
            "difficulty": q.difficulty,
            "text": q.text,
            "options": list(q.options or []),
            "selected_option": d.get("selected_option"),
            "correct_option": q.correct_option,
            "is_correct": bool(d.get("is_correct")),
            "explanation": q.explanation,
            "seconds": d.get("seconds"),
        })

    base = _session_out(s).model_dump()
    return StudentAIQuizSessionDetail(**base, items=items, removed_count=len(details) - len(items))


@router.get("/stats")
async def get_stats(db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    stats = await _compute_stats(db, user.id)
    stats["quota"] = (await _quota(db, user.id)).model_dump()
    return stats


@router.get("/export")
async def export_questions(
    format: str = Query("pdf", pattern="^(pdf|docx)$"),
    answers: bool = Query(False, description="Append an answer key (with explanations) on a new page"),
    ids: Optional[str] = Query(None, description="Comma-separated question ids; omit to export the whole practice set"),
    written_ids: Optional[str] = Query(None, description="Comma-separated written (essay/coding) question ids"),
    unified_order: Optional[str] = Query(None, description="Comma-separated keys like mcq-1,w-2 for mixed ordering"),
    title: Optional[str] = Query(None, max_length=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_student_ai_user),
):
    """Downloads the student's own AI practice questions as a print-ready
    question paper (PDF or Word), using the same builder as the admin
    paper export (GET /admin/ai/batches/{id}/export). Questions are grouped
    by subject, one section each. The answer key is only included when
    answers=true, on its own page at the end."""
    stmt = select(StudentAIQuestion).where(StudentAIQuestion.user_id == user.id)
    order: Dict[int, int] = {}
    if ids:
        try:
            wanted = [int(x) for x in ids.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(400, "ids must be comma-separated integers")
        if not wanted:
            raise HTTPException(400, "No question ids given")
        if len(wanted) > MAX_EXPORT_QUESTIONS:
            raise HTTPException(400, f"You can export at most {MAX_EXPORT_QUESTIONS} questions at a time")
        order = {qid: i for i, qid in enumerate(wanted)}
        stmt = stmt.where(StudentAIQuestion.id.in_(wanted))

    rows = (await db.execute(stmt.order_by(StudentAIQuestion.id).limit(MAX_EXPORT_QUESTIONS))).scalars().all()
    if order:
        rows = sorted(rows, key=lambda q: order.get(q.id, 0))

    w_rows: List[StudentAIWritten] = []
    if written_ids:
        try:
            w_wanted = [int(x) for x in written_ids.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(400, "written_ids must be comma-separated integers")
        if w_wanted:
            w_order = {wid: i for i, wid in enumerate(w_wanted)}
            w_rows = (await db.execute(
                select(StudentAIWritten).where(
                    StudentAIWritten.user_id == user.id,
                    StudentAIWritten.id.in_(w_wanted),
                )
            )).scalars().all()
            w_rows = sorted(w_rows, key=lambda w: w_order.get(w.id, 0))

    if not rows and not w_rows:
        raise HTTPException(409, "There are no questions to export yet")

    def _build_mcq(q: StudentAIQuestion, num: int):
        pq = paper_export.build_paper_question(q, num)
        pq.marks = float({"easy": 1, "medium": 2, "hard": 3}.get(q.difficulty, 1))
        pq.negative_marks = pq.marks / 4
        return pq

    def _build_written(w: StudentAIWritten, num: int):
        kind_label = "Coding" if w.kind == "code" else "Essay"
        w_marks = float(w.marks or {"easy": 5, "medium": 8, "hard": 10}.get(w.difficulty, 8))
        return paper_export.PaperQuestion(
            number=num,
            text=f"[{kind_label}] {w.prompt}",
            qtype="descriptive",
            options=[],
            marks=w_marks,
            negative_marks=0,
            answer_text=w.model_answer or "",
            explanation=None,
        )

    number = 0
    sections: List[paper_export.PaperSection] = []
    if unified_order:
        mcq_map = {q.id: q for q in rows}
        w_map = {w.id: w for w in w_rows}
        mixed_built = []
        seen = set()
        for raw_key in unified_order.split(","):
            key = raw_key.strip()
            if not key or key in seen:
                continue
            seen.add(key)
            if key.startswith("mcq-"):
                qid = int(key[4:]) if key[4:].isdigit() else None
                if qid is not None and qid in mcq_map:
                    number += 1
                    mixed_built.append(_build_mcq(mcq_map.pop(qid), number))
            elif key.startswith("w-"):
                wid = int(key[2:]) if key[2:].isdigit() else None
                if wid is not None and wid in w_map:
                    number += 1
                    mixed_built.append(_build_written(w_map.pop(wid), number))
        for q in mcq_map.values():
            number += 1
            mixed_built.append(_build_mcq(q, number))
        for w in w_map.values():
            number += 1
            mixed_built.append(_build_written(w, number))
        sections.append(paper_export.PaperSection(name="Questions", questions=mixed_built))
    else:
        by_subject: Dict[str, List[StudentAIQuestion]] = {}
        for q in rows:
            by_subject.setdefault(q.subject, []).append(q)
        for subject, items in by_subject.items():
            built = []
            for q in items:
                number += 1
                built.append(_build_mcq(q, number))
            sections.append(paper_export.PaperSection(name=subject, questions=built))
        if w_rows:
            w_built = []
            for w in w_rows:
                number += 1
                w_built.append(_build_written(w, number))
            sections.append(paper_export.PaperSection(name="Written (Essay & Coding)", questions=w_built))

    doc_title = (title or "").strip() or "AI Practice Questions"
    doc = paper_export.PaperDocument(
        title=doc_title,
        subtitle="Self-generated practice set",
        duration_minutes=len(rows),            # 1 minute per question
        instructions=[
            "MCQ marks: easy 1, medium 2, hard 3 (wrong answer loses 1/4 mark). Essay & Coding marks: easy 5, medium 8, hard 10 (no negative marking).",
            "Choose the single best option for every question.",
            DISCLAIMER,
        ],
        sections=sections,
        include_answer_key=answers,
    )

    try:
        if format == "docx":
            content = await run_in_threadpool(paper_export.build_docx, doc)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            content = await run_in_threadpool(paper_export.build_pdf, doc)
            media = "application/pdf"
    except Exception as exc:  # layout/lib failure -- surface a clean error
        logger.exception("Student AI export failed for user %s", user.id)
        raise HTTPException(500, f"Couldn't build the {format.upper()} file: {exc}")

    base = re.sub(r"[^\w\- ]+", "", doc_title, flags=re.UNICODE).strip().replace(" ", "_")
    filename = f"{base or 'practice_questions'}.{format}"
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
