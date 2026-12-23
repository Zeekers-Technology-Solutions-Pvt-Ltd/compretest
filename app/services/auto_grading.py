"""Shared grading helpers for written answers (essay and coding).

* recompute_attempt() - one place that turns per-question marks into the
  attempt score / percentage / pass-fail / status. Used by the teacher grade
  route and by AI auto-grading so both always agree.
* auto_ai_grade_attempt() - runs right after a student submits: Gemini marks
  every answered written question against the model answer (stored in
  Question.explanation) and rubric (Question.expected_answers). The marks are
  saved with source "ai" and the attempt moves to status "ai_graded". Students
  do not see these marks until a teacher saves them (source "teacher").
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.quiz import Quiz, QuizAttempt
from app.services import question_bank
from app.services.question_types import WRITTEN_TYPES, score_attempt

logger = logging.getLogger(__name__)


def recompute_attempt(attempt: QuizAttempt, quiz: Quiz | None, questions) -> None:
    """Recompute score fields and status from attempt.manual_grades.

    status:
      grading_pending - some answered written question has no marks yet
      ai_graded       - every one is marked, but at least one only by the AI
      graded          - every answered written question was saved by a teacher
    """
    written = {q.id: q for q in questions if q.question_type in WRITTEN_TYPES}
    grades = dict(attempt.manual_grades or {})
    answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    summary = score_attempt(questions, answers, ignore_negative=(attempt.scoring_mode == "no_negative"))

    written_total = sum(q.points for q in written.values())
    written_earned = sum((grades.get(str(qid)) or {}).get("points", 0) for qid in written)
    graded_count = sum(1 for qid in written if str(qid) in grades)

    answered = [qid for qid in written if (attempt.answers or {}).get(str(qid)) not in (None, "")]
    pending = [qid for qid in answered if str(qid) not in grades]
    ai_only = [qid for qid in answered if (grades.get(str(qid)) or {}).get("source") != "teacher"]

    total_points = summary["max_points"] + written_total
    attempt.score = summary["correct_answers"] + graded_count
    attempt.total = len(questions)
    attempt.max_points = total_points
    attempt.total_points = total_points
    attempt.obtained_points = summary["earned_points"] + written_earned
    attempt.percentage = round((attempt.obtained_points / total_points * 100) if total_points else 0, 2)
    attempt.correct_answers = summary["correct_answers"]
    attempt.incorrect_answers = summary["incorrect_answers"]
    attempt.partial_answers = summary["partial_answers"]
    attempt.unanswered_questions = summary["unanswered_questions"]

    passing = quiz.passing_percentage if quiz else 0
    if pending:
        attempt.status = "grading_pending"
        attempt.passed = None
    elif ai_only:
        attempt.status = "ai_graded"
        attempt.passed = attempt.percentage >= passing
    else:
        attempt.status = "graded"
        attempt.passed = attempt.percentage >= passing


def auto_grade_enabled() -> bool:
    return os.getenv("AI_AUTO_GRADE", "true").strip().lower() not in {"0", "false", "no"}


async def auto_ai_grade_attempt(attempt_id: int) -> None:
    """Background task: AI-mark the written answers of a freshly submitted attempt."""
    if not auto_grade_enabled():
        return
    from app.services.ai_grading import grade_essay_answers_with_ai

    try:
        async with AsyncSessionLocal() as db:
            attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == attempt_id))).scalar_one_or_none()
            if attempt is None or attempt.status != "grading_pending":
                return
            quiz = (await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))).scalar_one_or_none()
            questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)
            grades = dict(attempt.manual_grades or {})
            items = []
            for q in questions:
                if q.question_type not in WRITTEN_TYPES or str(q.id) in grades:
                    continue
                given = (attempt.answers or {}).get(str(q.id))
                if given in (None, ""):
                    continue
                key = q.explanation or ""
                if q.expected_answers:
                    key += "\nRubric points:\n- " + "\n- ".join(str(r) for r in q.expected_answers)
                items.append({
                    "question_id": q.id,
                    "question_text": ("[Coding question: judge the logic and correctness, any language is fine]\n" if q.question_type == "coding" else "") + q.text,
                    "model_answer": key.strip(),
                    "student_answer": given,
                    "max_points": q.points,
                    "is_code": q.question_type == "coding",
                })
            if not items:
                return
            suggestions = await grade_essay_answers_with_ai(items, os.getenv("AI_AUTO_GRADE_LENIENCY", "strict"))
            by_id = {int(s["question_id"]): s for s in suggestions}
            for item in items:
                s = by_id.get(item["question_id"])
                if not s:
                    continue
                points = max(0.0, min(float(s.get("points", 0)), float(item["max_points"])))
                grades[str(item["question_id"])] = {
                    "points": points, "feedback": s.get("reasoning") or s.get("feedback") or "", "source": "ai",
                }
            attempt.manual_grades = grades
            recompute_attempt(attempt, quiz, questions)
            await db.commit()
    except Exception:  # noqa: BLE001 - the attempt simply stays "grading pending" for a teacher
        logger.exception("AI auto-grading failed for attempt %s", attempt_id)
