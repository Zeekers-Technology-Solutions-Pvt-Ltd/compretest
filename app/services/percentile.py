"""Entrance-exam-style percentile ranking for a quiz's attempts.

Percentile here follows the same "equal-or-below" convention official
exams (CAT, JEE, NEET, etc.) use:

    percentile = (attempts scoring <= this one) / total attempts * 100

This is deliberately NOT "strictly below / total", because that formula
splits the top spot between tied leaders (e.g. 98th percentile each for
2 tied toppers out of 100) instead of giving every tied topper the 100th
percentile, which is what students actually expect to see.
"""
import bisect
from typing import Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import QuizAttempt

# Attempt statuses that carry a final, trustworthy percentage. Excludes
# "grading_pending", "in_progress" -- an attempt still awaiting manual
# essay grading has an incomplete score and must not be counted (either
# as itself, or as part of the population other students are ranked
# against) until it's graded.
FINAL_STATUSES = ("submitted", "auto_submitted", "expired", "graded")


async def compute_quiz_percentiles(
    db: AsyncSession,
    quiz_id: int,
    best_per_student: bool = True,
) -> Dict[int, float]:
    """Return {attempt_id: percentile} for every finalized attempt in a quiz.

    `best_per_student` (default True) folds a student's retakes down to
    their best percentage for both the ranking population and their own
    percentile, so allow_retakes doesn't let one student pad the
    population or get ranked against their own earlier, worse attempt.
    Guest (no user_id) attempts are never folded into anyone else's -- each
    guest attempt is its own "student" for this purpose.
    """
    attempts = (await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.quiz_id == quiz_id,
            QuizAttempt.submitted.is_(True),
            QuizAttempt.status.in_(FINAL_STATUSES),
        )
    )).scalars().all()

    if not attempts:
        return {}

    if best_per_student:
        best_by_key: Dict[object, float] = {}
        for a in attempts:
            key = a.user_id if a.user_id is not None else f"guest:{a.id}"
            pct = float(a.percentage or 0)
            if key not in best_by_key or pct > best_by_key[key]:
                best_by_key[key] = pct
        population = sorted(best_by_key.values())
    else:
        population = sorted(float(a.percentage or 0) for a in attempts)

    total = len(population)

    def percentile_for(pct: float) -> float:
        count_le = bisect.bisect_right(population, pct)
        return round((count_le / total) * 100, 2)

    return {a.id: percentile_for(float(a.percentage or 0)) for a in attempts}


async def attempt_percentile(db: AsyncSession, attempt: QuizAttempt) -> Optional[float]:
    """Convenience single-attempt lookup -- computes the whole quiz's
    percentiles (cheap: one query) and returns just this attempt's.
    Returns None if the attempt isn't finalized yet (see FINAL_STATUSES)."""
    if attempt.status not in FINAL_STATUSES:
        return None
    percentiles = await compute_quiz_percentiles(db, attempt.quiz_id)
    return percentiles.get(attempt.id)
