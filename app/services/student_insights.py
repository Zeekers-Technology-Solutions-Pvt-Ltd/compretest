"""Student performance insights -- "which subjects/chapters am I weak in?".

Pure analysis (no database, no network) over per-question records taken
from a student's submitted attempts of one exam (e.g. NEET). The DB loader
that produces those records lives at the bottom (`load_records`, lazy
imports) so everything above it can be unit-tested with plain dataclasses.

    load_records()  ->  [QRecord]  ->  analyze()  ->  dict for the API
                                                   \\-> also the input of the
                                                       AI study-plan step
                                                       (app/services/study_resources.py)

Subject resolution matters for NEET: imported questions (neetprep_import,
paper ingestion) usually keep the CHAPTER in Question.category, not the
subject. So a question's subject is resolved, in order, from
  1. an explicit tag  "subject:physics"
  2. category / topic / tags that literally equal one of the exam's subjects
  3. the quiz's own exam_subject (subject-wise tests)
  4. a built-in NEET chapter map (unique chapter names only)
Anything left is reported as "Unclassified" (and counted, so an admin can tag it).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ── thresholds (accuracy = correct / attempted, partial counts half) ───
WEAK_BELOW = 50.0
STRONG_FROM = 75.0
MIN_SUBJECT_ATTEMPTED = 5     # fewer attempted questions -> "insufficient_data"
MIN_TOPIC_ATTEMPTED = 2
AVOIDED_SKIP_SHARE = 0.6      # >=60% of a chapter's questions skipped -> "avoided"
UNCLASSIFIED = "Unclassified"


@dataclass
class QRecord:
    attempt_id: int
    subject: str
    chapter: str                  # what we analyse at (never empty)
    subtopic: Optional[str]
    difficulty: Optional[str]
    question_type: str            # multiple_choice | true_false | multiple_select | short_answer | matching | essay
    status: str                   # correct | partial | wrong | skipped
    points: float                 # earned (negative when marked wrong)
    max_points: float
    seconds: Optional[float]


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


# ── NEET chapter -> subject family (only chapters that belong to ONE subject) ──
_NEET_CHAPTERS: Dict[str, List[str]] = {
    "physics": [
        "physical world", "units and measurements", "motion in a straight line", "motion in a plane",
        "laws of motion", "work energy and power", "system of particles and rotational motion",
        "rotational motion", "gravitation", "mechanical properties of solids", "mechanical properties of fluids",
        "thermal properties of matter", "kinetic theory", "oscillations", "waves", "electric charges and fields",
        "electrostatic potential and capacitance", "electrostatics", "current electricity",
        "moving charges and magnetism", "magnetism and matter", "electromagnetic induction",
        "alternating current", "electromagnetic waves", "ray optics", "wave optics", "optics",
        "dual nature of radiation and matter", "atoms", "nuclei", "semiconductor electronics",
        "communication systems", "kinematics", "projectile", "circular motion", "elasticity", "capacitance",
        "modern physics", "properties of matter", "heat and thermodynamics", "simple harmonic motion",
    ],
    "chemistry": [
        "some basic concepts of chemistry", "mole concept", "structure of atom", "classification of elements",
        "periodic table", "chemical bonding", "states of matter", "chemical equilibrium", "ionic equilibrium",
        "redox reactions", "hydrogen", "s-block elements", "p-block elements", "d and f block", "d- and f-block",
        "coordination compounds", "general organic chemistry", "organic chemistry", "hydrocarbons",
        "haloalkanes", "alcohols phenols and ethers", "aldehydes ketones", "amines", "polymers",
        "chemistry in everyday life", "solutions", "electrochemistry", "chemical kinetics", "surface chemistry",
        "solid state", "environmental chemistry", "metallurgy", "chemical thermodynamics", "thermochemistry",
        "stoichiometry", "isomerism", "carboxylic acids", "biomolecules chemistry",
    ],
    "botany": [
        "the living world", "biological classification", "plant kingdom", "morphology of flowering plants",
        "anatomy of flowering plants", "cell the unit of life", "cell cycle and cell division",
        "transport in plants", "mineral nutrition", "photosynthesis", "respiration in plants",
        "plant growth and development", "sexual reproduction in flowering plants", "organisms and populations",
        "ecosystem", "biodiversity and conservation", "microbes in human welfare", "biotechnology",
        "strategies for enhancement in food production", "environmental issues", "plant physiology",
    ],
    "zoology": [
        "animal kingdom", "structural organisation in animals", "digestion and absorption",
        "breathing and exchange of gases", "body fluids and circulation", "excretory products",
        "locomotion and movement", "neural control and coordination", "chemical coordination and integration",
        "human reproduction", "reproductive health", "evolution", "human health and disease",
        "principles of inheritance and variation", "molecular basis of inheritance", "genetics",
        "human physiology", "animal husbandry",
    ],
}
_CHAPTER_INDEX: List[Tuple[str, str]] = [
    (_norm(name), fam) for fam, names in _NEET_CHAPTERS.items() for name in names
]


def _chapter_family(*texts: Optional[str]) -> Optional[str]:
    for t in texts:
        n = _norm(t)
        if not n:
            continue
        for key, fam in _CHAPTER_INDEX:
            if n == key:
                return fam
        for key, fam in _CHAPTER_INDEX:
            if len(key) >= 8 and (key in n or n in key and len(n) >= 8):
                return fam
    return None


class SubjectResolver:
    def __init__(self, subject_names: Iterable[str]):
        self.names = list(subject_names)
        self._by_norm = {_norm(n): n for n in self.names}

    def _match(self, text: Optional[str]) -> Optional[str]:
        return self._by_norm.get(_norm(text)) if text else None

    def _family_to_subject(self, family: str) -> Optional[str]:
        direct = self._by_norm.get(family)
        if direct:
            return direct
        if family in ("botany", "zoology"):
            return self._by_norm.get("biology")
        return None

    def resolve(self, *, category: Optional[str], topic: Optional[str], tags: List[str],
                quiz_subject: Optional[str]) -> str:
        for t in tags or []:
            if isinstance(t, str) and t.lower().startswith("subject:"):
                hit = self._match(t.split(":", 1)[1].strip())
                if hit:
                    return hit
        for cand in [category, topic, *(tags or [])]:
            hit = self._match(cand)
            if hit:
                return hit
        hit = self._match(quiz_subject)
        if hit:
            return hit
        fam = _chapter_family(category, topic)
        if fam:
            hit = self._family_to_subject(fam)
            if hit:
                return hit
        return UNCLASSIFIED

    def chapter_label(self, category: Optional[str], topic: Optional[str]) -> str:
        """Prefer the category unless it merely repeats a subject name."""
        if category and not self._match(category):
            return category.strip()
        if topic and not self._match(topic):
            return topic.strip()
        return category.strip() if category else "General"


# ── analysis ───────────────────────────────────────────────────────────

def _acc(correct: int, partial: int, attempted: int) -> Optional[float]:
    if attempted <= 0:
        return None
    return round((correct + 0.5 * partial) / attempted * 100, 1)


def _bucket() -> Dict[str, Any]:
    return {"total": 0, "correct": 0, "partial": 0, "wrong": 0, "skipped": 0,
            "earned": 0.0, "lost": 0.0, "seconds": 0.0, "timed": 0}


def _add(b: Dict[str, Any], r: QRecord) -> None:
    b["total"] += 1
    b[r.status] += 1
    if r.points >= 0:
        b["earned"] += r.points
    else:
        b["lost"] += -r.points
    if r.seconds is not None and r.seconds > 0:
        b["seconds"] += r.seconds
        b["timed"] += 1


def _finish(b: Dict[str, Any]) -> Dict[str, Any]:
    attempted = b["correct"] + b["partial"] + b["wrong"]
    return {
        "total": b["total"], "attempted": attempted, "correct": b["correct"], "partial": b["partial"],
        "wrong": b["wrong"], "skipped": b["skipped"],
        "accuracy": _acc(b["correct"], b["partial"], attempted),
        "skip_rate": round(b["skipped"] / b["total"] * 100, 1) if b["total"] else 0.0,
        "marks_earned": round(b["earned"], 2), "marks_lost_to_negative": round(b["lost"], 2),
        "avg_seconds": round(b["seconds"] / b["timed"], 1) if b["timed"] else None,
    }


def _status(stats: Dict[str, Any], min_attempted: int) -> str:
    if stats["total"] == 0:
        return "not_covered"
    if stats["total"] >= 3 and stats["skipped"] / stats["total"] >= AVOIDED_SKIP_SHARE:
        return "avoided"
    if stats["attempted"] < min_attempted:
        return "insufficient_data"
    acc = stats["accuracy"] or 0.0
    if acc < WEAK_BELOW:
        return "weak"
    if acc >= STRONG_FROM:
        return "strong"
    return "average"


def analyze(records: List[QRecord], attempts: List[Dict[str, Any]], subject_names: List[str]) -> Dict[str, Any]:
    """`attempts`: [{"attempt_id","quiz_title","submitted_at","percentage"}] oldest first."""
    per_subject: Dict[str, Dict[str, Any]] = defaultdict(_bucket)
    per_chapter: Dict[Tuple[str, str], Dict[str, Any]] = defaultdict(_bucket)
    per_diff: Dict[str, Dict[str, Any]] = defaultdict(_bucket)
    per_type: Dict[str, Dict[str, Any]] = defaultdict(_bucket)
    per_attempt: Dict[int, Dict[str, Any]] = defaultdict(_bucket)
    overall = _bucket()

    for r in records:
        _add(per_subject[r.subject], r)
        _add(per_chapter[(r.subject, r.chapter)], r)
        _add(per_diff[(r.difficulty or "unknown").lower()], r)
        _add(per_type[r.question_type or "unknown"], r)
        _add(per_attempt[r.attempt_id], r)
        _add(overall, r)

    subjects: List[Dict[str, Any]] = []
    seen = set()
    for name in [*subject_names, *[s for s in per_subject if s not in subject_names]]:
        if name in seen:
            continue
        seen.add(name)
        if name == UNCLASSIFIED and name not in per_subject:
            continue
        stats = _finish(per_subject[name]) if name in per_subject else _finish(_bucket())
        stats["name"] = name
        stats["status"] = _status(stats, MIN_SUBJECT_ATTEMPTED)
        stats["share_of_questions"] = round(stats["total"] / overall["total"] * 100, 1) if overall["total"] else 0.0
        subjects.append(stats)
    order = {"weak": 0, "avoided": 1, "average": 2, "insufficient_data": 3, "strong": 4, "not_covered": 5}
    subjects.sort(key=lambda s: (order.get(s["status"], 9), s["accuracy"] if s["accuracy"] is not None else 101))

    chapters: List[Dict[str, Any]] = []
    for (subject, chapter), b in per_chapter.items():
        stats = _finish(b)
        stats.update(subject=subject, chapter=chapter, status=_status(stats, MIN_TOPIC_ATTEMPTED))
        chapters.append(stats)

    def weakness(c):  # lower = weaker; avoided chapters count as very weak
        return (c["accuracy"] if c["accuracy"] is not None else 0.0, -c["total"])

    weak = sorted([c for c in chapters if c["status"] in ("weak", "avoided")], key=weakness)
    strong = sorted([c for c in chapters if c["status"] == "strong"], key=lambda c: (-(c["accuracy"] or 0), -c["attempted"]))
    chapters.sort(key=lambda c: (order.get(c["status"], 9), weakness(c)))

    trend = []
    for a in attempts:
        st = _finish(per_attempt[a["attempt_id"]]) if a["attempt_id"] in per_attempt else _finish(_bucket())
        trend.append({**a, "correct": st["correct"], "wrong": st["wrong"], "skipped": st["skipped"],
                      "accuracy": st["accuracy"]})

    overall_stats = _finish(overall)
    pcts = [a["percentage"] for a in attempts if a.get("percentage") is not None]
    overall_stats.update(
        attempts=len(attempts),
        questions_seen=len(records),
        average_percentage=round(sum(pcts) / len(pcts), 1) if pcts else None,
        best_percentage=max(pcts) if pcts else None,
        latest_percentage=pcts[-1] if pcts else None,
        trend_delta=round(sum(pcts[-2:]) / len(pcts[-2:]) - sum(pcts[:2]) / len(pcts[:2]), 1) if len(pcts) >= 3 else None,
    )

    difficulty = []
    for name in ("easy", "medium", "hard", "unknown"):
        if name in per_diff:
            st = _finish(per_diff[name]); st["level"] = name
            difficulty.append(st)

    question_types = []
    for name in ("multiple_choice", "true_false", "multiple_select", "short_answer", "matching", "essay", "unknown"):
        if name in per_type:
            st = _finish(per_type[name]); st["type"] = name
            question_types.append(st)

    result = {
        "overall": overall_stats,
        "subjects": subjects,
        "chapters": chapters,
        "weak_chapters": weak[:10],
        "strong_chapters": strong[:5],
        "difficulty": difficulty,
        "question_types": question_types,
        "attempts": trend,
        "uncovered_subjects": [s["name"] for s in subjects if s["status"] == "not_covered"],
        "unclassified_questions": per_subject[UNCLASSIFIED]["total"] if UNCLASSIFIED in per_subject else 0,
    }
    result["insights"] = rule_insights(result)
    return result


def rule_insights(a: Dict[str, Any]) -> List[str]:
    """Short plain-English observations computed from the numbers alone."""
    out: List[str] = []
    ov = a["overall"]
    if not ov["total"]:
        return out
    real = [s for s in a["subjects"] if s["status"] not in ("not_covered",)]
    weak_subjects = [s for s in real if s["status"] == "weak"]
    if weak_subjects:
        names = ", ".join(f"{s['name']} ({s['accuracy']:.0f}%)" for s in weak_subjects)
        out.append(f"Weak subjects: {names}. Prioritise these first.")
    ranked = [s for s in real if s["accuracy"] is not None and s["attempted"] >= MIN_SUBJECT_ATTEMPTED]
    if len(ranked) >= 2:
        best, worst = max(ranked, key=lambda s: s["accuracy"]), min(ranked, key=lambda s: s["accuracy"])
        if best["accuracy"] - worst["accuracy"] >= 15:
            out.append(f"Strongest: {best['name']} ({best['accuracy']:.0f}%). Weakest: {worst['name']} ({worst['accuracy']:.0f}%).")
    if a["uncovered_subjects"]:
        out.append("Not practised yet: " + ", ".join(a["uncovered_subjects"]) + ".")
    if ov["skip_rate"] >= 25:
        out.append(f"You left {ov['skip_rate']:.0f}% of questions unanswered. Practise educated guessing on questions you can eliminate options for.")
    avoided = [c for c in a["chapters"] if c["status"] == "avoided"][:3]
    if avoided:
        out.append("You keep skipping: " + ", ".join(f"{c['chapter']} ({c['subject']})" for c in avoided) + ".")
    if ov["marks_lost_to_negative"] > 0 and ov["marks_earned"]:
        out.append(f"Negative marking cost you {ov['marks_lost_to_negative']:.0f} marks. Skip when less than ~60% sure.")
    slow = [s for s in real if s["avg_seconds"] and s["avg_seconds"] > 90 and (s["accuracy"] or 100) < WEAK_BELOW]
    for s in slow[:2]:
        out.append(f"In {s['name']} you spend {s['avg_seconds']:.0f}s per question yet get {s['accuracy']:.0f}% right, which points to concept gaps rather than speed.")
    hard = next((d for d in a["difficulty"] if d["level"] == "easy"), None)
    if hard and hard["accuracy"] is not None and hard["attempted"] >= 5 and hard["accuracy"] < 70:
        out.append(f"You get only {hard['accuracy']:.0f}% of EASY questions right. Revise the basics (NCERT) before harder practice.")
    if ov.get("trend_delta") is not None:
        if ov["trend_delta"] >= 5:
            out.append(f"Improving: recent tests are {ov['trend_delta']:.0f} points above your first ones.")
        elif ov["trend_delta"] <= -5:
            out.append(f"Scores are down {abs(ov['trend_delta']):.0f} points versus your first tests. Review recent mistakes.")
    if a["unclassified_questions"]:
        out.append(f"{a['unclassified_questions']} question(s) have no subject tag, so they are not counted in any subject.")
    return out


# ── DB loader (lazy imports keep the analysis above dependency-free) ───

async def load_records(db, user_id: int, exam, subjects) -> Tuple[List[QRecord], List[Dict[str, Any]]]:
    """Every autogradable question the student has answered/skipped in
    submitted attempts of quizzes tagged with `exam`, plus per-attempt
    metadata (oldest first). `subjects` = exam.subjects (ExamSubject rows)."""
    from sqlalchemy import select
    from app.models.quiz import Question, Quiz, QuizAttempt
    from app.services import question_bank
    from app.services.question_types import grade_question

    rows = (await db.execute(
        select(QuizAttempt, Quiz)
        .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
        .where(QuizAttempt.user_id == user_id, QuizAttempt.submitted.is_(True), Quiz.exam_id == exam.id)
        .order_by(QuizAttempt.submitted_at, QuizAttempt.id)
    )).all()
    if not rows:
        return [], []

    subj_by_id = {s.id: s.name for s in subjects}
    resolver = SubjectResolver(subj_by_id.values())

    quiz_qids: Dict[int, List[int]] = {}
    wanted: set = set()
    for attempt, quiz in rows:
        ids = list(attempt.question_order or [])
        if not ids:  # attempts made before question_order existed
            if quiz.id not in quiz_qids:
                quiz_qids[quiz.id] = await question_bank.list_quiz_question_ids(db, quiz.id)
            ids = quiz_qids[quiz.id]
        quiz_qids[(attempt.id, "ids")] = ids  # type: ignore[index]
        wanted.update(ids)

    questions = {}
    if wanted:
        questions = {q.id: q for q in (await db.execute(select(Question).where(Question.id.in_(wanted)))).scalars()}

    records: List[QRecord] = []
    attempts_meta: List[Dict[str, Any]] = []
    for attempt, quiz in rows:
        attempts_meta.append({
            "attempt_id": attempt.id, "quiz_title": quiz.title,
            "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
            "percentage": attempt.percentage if quiz.show_results else None,
        })
        answers = {str(k): v for k, v in (attempt.answers or {}).items()}
        times = attempt.question_times or {}
        quiz_subject = subj_by_id.get(quiz.exam_subject_id) if quiz.exam_subject_id else None
        for qid in quiz_qids[(attempt.id, "ids")]:  # type: ignore[index]
            q = questions.get(qid)
            if q is None or q.question_type in ("essay", "coding"):
                continue
            given = answers.get(str(qid))
            is_correct, points, _ = grade_question(q, given)
            if given in (None, "", [], {}):
                status, points = "skipped", 0.0
            elif is_correct:
                status = "correct"
            elif points and float(points) > 0:
                status = "partial"
            else:
                status = "wrong"
            secs = times.get(str(qid))
            records.append(QRecord(
                attempt_id=attempt.id,
                subject=resolver.resolve(category=q.category, topic=q.topic, tags=q.tags or [], quiz_subject=quiz_subject),
                chapter=resolver.chapter_label(q.category, q.topic),
                subtopic=q.topic,
                difficulty=q.difficulty,
                question_type=q.question_type,
                status=status,
                points=float(points or 0),
                max_points=float(q.points or 0),
                seconds=float(secs) if isinstance(secs, (int, float)) else None,
            ))
    return records, attempts_meta


async def load_all_records(db, user_id: int) -> Tuple[List[QRecord], List[Dict[str, Any]], List[str]]:
    """Cross-exam / cross-quiz counterpart of load_records above -- every
    autogradable question the student has answered/skipped across EVERY
    submitted attempt they have, regardless of which exam (or no exam at
    all) the quiz was tagged with. Backs the "complete analysis" overview
    (GET /user/analysis) rather than one exam's weak-areas page.

    Subject resolution reuses the same SubjectResolver as load_records,
    but since attempts here can span many different exams (each with its
    own ExamSubject rows) or no exam at all (a plain org quiz, which only
    ever has Quiz.subject/Quiz.topic, no exam_subject_id), the resolver is
    seeded with the union of every exam subject the student has ever been
    tested on PLUS every distinct Quiz.subject value seen -- and each
    record's quiz_subject fallback is the quiz's own `subject` column
    (not just exam_subject_id, unlike load_records, since most org quizzes
    have no exam tag at all).

    Returns (records, attempts_meta, subject_names) -- subject_names is the
    resolver's own seed list, handed back so analyze() can list every
    subject the student has touched even ones with zero matching records
    after resolution.
    """
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from app.models.quiz import Question, Quiz, QuizAttempt
    from app.models.exam import Exam
    from app.services import question_bank
    from app.services.question_types import grade_question

    rows = (await db.execute(
        select(QuizAttempt, Quiz)
        .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
        .where(QuizAttempt.user_id == user_id, QuizAttempt.submitted.is_(True))
        .order_by(QuizAttempt.submitted_at, QuizAttempt.id)
    )).all()
    # No early return on an empty `rows`: a student who has only ever taken
    # AI Practice timed quizzes has no QuizAttempt rows at all, but still has
    # data to analyse (merged in from StudentAIQuizSession at the bottom).

    exam_ids = {quiz.exam_id for _, quiz in rows if quiz.exam_id}
    exam_subjects_by_exam: Dict[int, Dict[int, str]] = {}
    subject_name_set: List[str] = []
    if exam_ids:
        exams = (await db.execute(
            select(Exam).options(selectinload(Exam.subjects)).where(Exam.id.in_(exam_ids))
        )).scalars().all()
        for exam in exams:
            exam_subjects_by_exam[exam.id] = {s.id: s.name for s in exam.subjects}
            for s in exam.subjects:
                if s.name not in subject_name_set:
                    subject_name_set.append(s.name)
    for _, quiz in rows:
        if quiz.subject and quiz.subject not in subject_name_set:
            subject_name_set.append(quiz.subject)

    resolver = SubjectResolver(subject_name_set)

    quiz_qids: Dict[Any, List[int]] = {}
    wanted: set = set()
    for attempt, quiz in rows:
        ids = list(attempt.question_order or [])
        if not ids:
            if quiz.id not in quiz_qids:
                quiz_qids[quiz.id] = await question_bank.list_quiz_question_ids(db, quiz.id)
            ids = quiz_qids[quiz.id]
        quiz_qids[(attempt.id, "ids")] = ids
        wanted.update(ids)

    questions = {}
    if wanted:
        questions = {q.id: q for q in (await db.execute(select(Question).where(Question.id.in_(wanted)))).scalars()}

    records: List[QRecord] = []
    attempts_meta: List[Dict[str, Any]] = []
    for attempt, quiz in rows:
        attempts_meta.append({
            "attempt_id": attempt.id, "quiz_title": quiz.title,
            "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
            "percentage": attempt.percentage if quiz.show_results else None,
        })
        answers = {str(k): v for k, v in (attempt.answers or {}).items()}
        times = attempt.question_times or {}
        exam_subj_map = exam_subjects_by_exam.get(quiz.exam_id, {}) if quiz.exam_id else {}
        # Prefer the tagged ExamSubject's name (subject-wise tests); fall
        # back to the quiz's own `subject` column, which is the only
        # subject info a non-exam-tagged org quiz has at all.
        quiz_subject = exam_subj_map.get(quiz.exam_subject_id) if quiz.exam_subject_id else None
        quiz_subject = quiz_subject or quiz.subject
        for qid in quiz_qids[(attempt.id, "ids")]:
            q = questions.get(qid)
            if q is None or q.question_type in ("essay", "coding"):
                continue
            given = answers.get(str(qid))
            is_correct, points, _ = grade_question(q, given)
            if given in (None, "", [], {}):
                status, points = "skipped", 0.0
            elif is_correct:
                status = "correct"
            elif points and float(points) > 0:
                status = "partial"
            else:
                status = "wrong"
            secs = times.get(str(qid))
            records.append(QRecord(
                attempt_id=attempt.id,
                subject=resolver.resolve(category=q.category, topic=q.topic, tags=q.tags or [], quiz_subject=quiz_subject),
                chapter=resolver.chapter_label(q.category, q.topic),
                subtopic=q.topic,
                difficulty=q.difficulty,
                question_type=q.question_type,
                status=status,
                points=float(points or 0),
                max_points=float(q.points or 0),
                seconds=float(secs) if isinstance(secs, (int, float)) else None,
            ))
    # AI Practice timed quizzes are stored in their own tables
    # (StudentAIQuizSession), not as QuizAttempt rows, so they were never
    # counted here: a student could finish a timed AI quiz, see it on the
    # Results page, and still get "No attempts yet" on My Analysis.
    ai_records, ai_meta = await _load_ai_session_records(db, user_id, resolver)
    records.extend(ai_records)
    attempts_meta.extend(ai_meta)
    # analyze() expects attempts oldest-first (trend, best/latest score).
    attempts_meta.sort(key=_attempt_meta_sort_key)
    return records, attempts_meta, subject_name_set


def _attempt_meta_sort_key(meta: Dict[str, Any]):
    from datetime import datetime
    raw = meta.get("submitted_at")
    if not raw:
        return datetime.min
    try:
        return datetime.fromisoformat(raw).replace(tzinfo=None)
    except ValueError:
        return datetime.min


# NEET marking used by AI Practice timed quizzes (see student_ai router).
_AI_MARKS_CORRECT = 4.0
_AI_MARKS_WRONG = 1.0


async def _load_ai_session_records(db, user_id: int, resolver: SubjectResolver) -> Tuple[List[QRecord], List[Dict[str, Any]]]:
    """QRecords + attempt metadata for the student's submitted AI Practice
    timed quizzes. Each session's `details` is
    [{question_id, selected_option, is_correct, seconds}]; subject /
    chapter / difficulty come from the StudentAIQuestion row. Session ids
    are negated to make the attempt_id, so they can never collide with a
    real QuizAttempt id. Questions the student later removed from their
    practice set are skipped (their subject/chapter is gone)."""
    from sqlalchemy import select
    from app.models.student_ai import StudentAIQuestion, StudentAIQuizSession

    sessions = (await db.execute(
        select(StudentAIQuizSession)
        .where(StudentAIQuizSession.user_id == user_id)
        .order_by(StudentAIQuizSession.created_at, StudentAIQuizSession.id)
    )).scalars().all()
    if not sessions:
        return [], []

    qids = {
        d.get("question_id") for s in sessions for d in (s.details or [])
        if isinstance(d, dict) and d.get("question_id") is not None
    }
    questions: Dict[int, Any] = {}
    if qids:
        questions = {
            q.id: q for q in (await db.execute(
                select(StudentAIQuestion).where(StudentAIQuestion.id.in_(qids))
            )).scalars()
        }

    records: List[QRecord] = []
    meta: List[Dict[str, Any]] = []
    for s in sessions:
        attempt_id = -s.id
        meta.append({
            "attempt_id": attempt_id,
            "quiz_title": "AI Practice timed quiz",
            "submitted_at": s.created_at.isoformat() if s.created_at else None,
            "percentage": round(s.score / s.max_score * 100, 2) if s.max_score else None,
        })
        wrong_points = _AI_MARKS_WRONG if s.negative_marking else 0.0
        for d in s.details or []:
            if not isinstance(d, dict):
                continue
            q = questions.get(d.get("question_id"))
            if q is None:
                continue
            if d.get("selected_option") is None:
                status, points = "skipped", 0.0
            elif d.get("is_correct"):
                status, points = "correct", _AI_MARKS_CORRECT
            else:
                status, points = "wrong", -wrong_points
            secs = d.get("seconds")
            records.append(QRecord(
                attempt_id=attempt_id,
                subject=resolver._match(q.subject) or q.subject,
                chapter=(q.chapter or "General").strip(),
                subtopic=None,
                difficulty=q.difficulty,
                question_type="multiple_choice",
                status=status,
                points=points,
                max_points=_AI_MARKS_CORRECT,
                seconds=float(secs) if isinstance(secs, (int, float)) else None,
            ))
    return records, meta
