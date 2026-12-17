"""Student AI Practice: essay and coding questions, graded by Gemini.

Flow: generate one question -> student writes an answer -> Gemini checks the
logic and main content against a rubric -> verdict (correct / partial /
incorrect), marks, feedback and a model answer. Also serves the practice
calendar for both multiple-choice and written practice."""
from __future__ import annotations

import calendar as _cal
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.quiz import now_ist
from app.models.student_ai import StudentAIQuestion, StudentAIWritten
from app.models.user import User
from app.routers.student_ai import get_student_ai_user
from app.services import student_ai_generator as gen

router = APIRouter(prefix="/student/ai", tags=["Student AI Practice"])

MARKS = {"essay": {"easy": 5, "medium": 8, "hard": 10}, "code": {"easy": 5, "medium": 8, "hard": 10}}
DAILY_LIMIT = 20


class WrittenGenerate(BaseModel):
    exam: str = Field(default="General practice", max_length=60)
    topic: str = Field(min_length=2, max_length=300)
    kind: str = Field(pattern="^(essay|code)$")
    difficulty: str = Field(pattern="^(easy|medium|hard)$")


class WrittenSubmit(BaseModel):
    answer_text: str = Field(min_length=1, max_length=12000)
    seconds: Optional[int] = Field(default=None, ge=0, le=86400)


class _QuestionSchema(BaseModel):
    prompt: str
    rubric: List[str]
    model_answer: str


class _GradeSchema(BaseModel):
    verdict: str          # correct | partial | incorrect
    score_percent: int    # 0-100
    feedback: str


def _out(w: StudentAIWritten, reveal: bool) -> dict:
    done = w.answered_at is not None
    return {
        "id": w.id, "exam": w.exam, "topic": w.topic, "kind": w.kind, "difficulty": w.difficulty,
        "marks": w.marks, "prompt": w.prompt, "created_at": w.created_at,
        "answered": done, "answer_text": w.answer_text if done else None,
        "verdict": w.verdict, "score": w.score, "feedback": w.feedback,
        "rubric": (w.rubric or []) if (done or reveal) else [],
        "model_answer": w.model_answer if done else None,
    }


@router.post("/written/generate", status_code=201)
async def generate_written(data: WrittenGenerate, db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    today = now_ist().replace(hour=0, minute=0, second=0, microsecond=0)
    used = (await db.execute(select(func.count(StudentAIWritten.id)).where(
        StudentAIWritten.user_id == user.id, StudentAIWritten.created_at >= today))).scalar() or 0
    if used >= DAILY_LIMIT:
        raise HTTPException(429, f"Daily limit of {DAILY_LIMIT} written questions reached. Try again tomorrow.")

    marks = MARKS[data.kind][data.difficulty]
    if data.kind == "code":
        brief = ("a programming problem the student solves by writing code (any language). Give a clear problem statement, "
                 "input/output expectations and one example. Rubric items must cover correct logic, handling of edge cases, "
                 "and complexity. model_answer is a correct reference solution with a short explanation.")
    else:
        brief = ("an elaborate descriptive question answered in a few paragraphs. Rubric items are the key points a full answer must "
                 "contain. model_answer is a complete model answer.")
    prompt = (
        f"You are a senior paper setter for {data.exam}. Write ONE {data.difficulty}-level question on: {data.topic}.\n"
        f"The question is {brief}\n"
        f"It is worth {marks} marks. Easy = direct and basic, medium = needs reasoning across ideas, hard = multi-step and demanding.\n"
        "Return a JSON array with exactly one object: prompt, rubric (4-7 short checkable points), model_answer."
    )
    try:
        items = await run_in_threadpool(gen._call_gemini_json, prompt, _QuestionSchema, 0.7)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    item = items[0] if items else None
    if item is None:
        raise HTTPException(502, "The AI returned no question. Please try again.")
    get = (lambda k: item.get(k) if isinstance(item, dict) else getattr(item, k, None))
    w = StudentAIWritten(
        user_id=user.id, exam=data.exam, topic=data.topic.strip(), kind=data.kind, difficulty=data.difficulty,
        marks=marks, prompt=get("prompt") or "", model_answer=get("model_answer") or "", rubric=list(get("rubric") or []),
    )
    db.add(w)
    await db.commit()
    await db.refresh(w)
    return _out(w, reveal=False)


@router.post("/written/{wid}/submit")
async def submit_written(wid: int, data: WrittenSubmit, db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    w = await db.get(StudentAIWritten, wid)
    if not w or w.user_id != user.id:
        raise HTTPException(404, "Question not found")
    # Allow re-attempting (Try again) so students can improve their answer.

    what = "code" if w.kind == "code" else "answer"
    prompt = (
        f"You are a strict but fair examiner for {w.exam}. Grade the student's {what}.\n\n"
        f"QUESTION ({w.marks} marks):\n{w.prompt}\n\nRUBRIC:\n- " + "\n- ".join(w.rubric or []) +
        f"\n\nREFERENCE ANSWER:\n{w.model_answer}\n\nSTUDENT {what.upper()}:\n{data.answer_text}\n\n"
        "Judge the logic and the main content, not wording or formatting. For code, accept any language and any correct approach; "
        "check logic, edge cases and complexity, and trace it mentally. verdict is 'correct' (score_percent 80-100), "
        "'partial' (30-79) or 'incorrect' (0-29). feedback: 2-5 sentences saying what is right, what is missing or wrong, and how to fix it. "
        "Return a JSON array with exactly one object: verdict, score_percent, feedback."
    )
    try:
        items = await run_in_threadpool(gen._call_gemini_json, prompt, _GradeSchema, 0.2)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    item = items[0] if items else None
    if item is None:
        raise HTTPException(502, "The AI could not grade this answer. Please try again.")
    get = (lambda k: item.get(k) if isinstance(item, dict) else getattr(item, k, None))
    pct = max(0, min(100, int(get("score_percent") or 0)))
    verdict = "correct" if pct >= 80 else "partial" if pct >= 30 else "incorrect"
    w.answer_text = data.answer_text
    w.verdict = verdict
    w.score = round(w.marks * pct / 100 * 2) / 2
    w.feedback = get("feedback") or ""
    w.seconds = data.seconds
    w.answered_at = now_ist()
    await db.commit()
    return _out(w, reveal=True)


@router.post("/written/{wid}/report")
async def report_written(wid: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    w = await db.get(StudentAIWritten, wid)
    if not w or w.user_id != user.id:
        raise HTTPException(404, "Question not found")
    if hasattr(w, "reported"):
        w.reported = True
        await db.commit()
    return {"ok": True, "id": wid, "reported": True}


@router.delete("/written/{wid}")
async def delete_written(wid: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    w = await db.get(StudentAIWritten, wid)
    if not w or w.user_id != user.id:
        raise HTTPException(404, "Question not found")
    await db.delete(w)
    await db.commit()
    return {"ok": True, "id": wid}


@router.get("/written")
async def list_written(
    date: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user),
):
    day = datetime.strptime(date, "%Y-%m-%d") if date else now_ist().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    start, end = day, day + timedelta(days=1)
    rows = (await db.execute(select(StudentAIWritten).where(
        StudentAIWritten.user_id == user.id,
        StudentAIWritten.created_at >= start, StudentAIWritten.created_at < end,
    ).order_by(StudentAIWritten.id.desc()))).scalars().all()
    return [_out(w, reveal=False) for w in rows]


@router.get("/calendar")
async def practice_calendar(month: str = Query(pattern=r"^\d{4}-\d{2}$"), db: AsyncSession = Depends(get_db), user: User = Depends(get_student_ai_user)):
    year, mon = int(month[:4]), int(month[5:])
    if not 1 <= mon <= 12:
        raise HTTPException(400, "Invalid month")
    start = datetime(year, mon, 1)
    end = datetime(year + (mon == 12), (mon % 12) + 1, 1)
    days: Dict[str, Dict[str, int]] = {}
    for model, key in ((StudentAIQuestion, "mcq"), (StudentAIWritten, "written")):
        rows = (await db.execute(
            select(func.date(model.created_at), func.count(model.id)).where(
                model.user_id == user.id, model.created_at >= start, model.created_at < end,
            ).group_by(func.date(model.created_at))
        )).all()
        for d, n in rows:
            days.setdefault(str(d), {"mcq": 0, "written": 0})[key] = int(n)
    return {"month": month, "days": days}
