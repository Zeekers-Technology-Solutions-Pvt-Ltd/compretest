"""Authoritative access checks for self-paced and group-assigned quizzes."""
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import GroupMember, Quiz, TestAssignment
from app.services.quiz_lifecycle import effective_quiz_status


def _now_naive() -> datetime:
    # Database timestamps in this legacy application are stored as naive IST.
    # Keep comparisons consistent until the project-wide timezone migration.
    from app.models.quiz import now_ist
    return now_ist()


async def eligible_group_assignment(
    db: AsyncSession, user_id: int, quiz_id: int, now: Optional[datetime] = None,
) -> Optional[TestAssignment]:
    """Return one active assignment the user can use, or None.

    A user in several assigned groups still receives one quiz card; callers
    must not expose an assignment id as an authorization bypass.
    """
    now = now or _now_naive()
    query = (
        select(TestAssignment)
        .join(GroupMember, GroupMember.group_id == TestAssignment.group_id)
        .where(
            TestAssignment.quiz_id == quiz_id,
            TestAssignment.group_id.is_not(None),
            TestAssignment.is_active.is_(True),
            GroupMember.student_id == user_id,
        )
        .order_by(TestAssignment.id)
    )
    for assignment in (await db.execute(query)).scalars():
        if assignment.available_from and now < assignment.available_from:
            continue
        if assignment.available_until and now > assignment.available_until:
            continue
        return assignment
    return None


async def eligible_group_assignments_bulk(
    db: AsyncSession, user_id: int, quiz_ids: list[int], now: Optional[datetime] = None,
) -> dict[int, TestAssignment]:
    """Bulk version of eligible_group_assignment() for many quizzes in ONE
    query instead of one per quiz -- see can_user_access_quizzes_bulk()
    below, which is what GET /user/quizzes now uses instead of calling
    can_user_access_quiz() (and therefore eligible_group_assignment()) in
    a per-quiz loop. That loop was the main N+1 behind a slow student
    dashboard: every group-audience quiz cost its own round trip.
    Returns {quiz_id: assignment} for whichever of quiz_ids the user
    currently has an eligible assignment for.
    """
    if not quiz_ids:
        return {}
    now = now or _now_naive()
    query = (
        select(TestAssignment)
        .join(GroupMember, GroupMember.group_id == TestAssignment.group_id)
        .where(
            TestAssignment.quiz_id.in_(quiz_ids),
            TestAssignment.group_id.is_not(None),
            TestAssignment.is_active.is_(True),
            GroupMember.student_id == user_id,
        )
        .order_by(TestAssignment.quiz_id, TestAssignment.id)
    )
    by_quiz: dict[int, TestAssignment] = {}
    for assignment in (await db.execute(query)).scalars():
        if assignment.quiz_id in by_quiz:
            continue  # already have an earlier-ordered eligible assignment for this quiz
        if assignment.available_from and now < assignment.available_from:
            continue
        if assignment.available_until and now > assignment.available_until:
            continue
        by_quiz[assignment.quiz_id] = assignment
    return by_quiz


async def can_user_access_quiz(db: AsyncSession, user_id: int, quiz: Quiz) -> bool:
    """Whether a user may see/start/submit a quiz.

    Gated on the explicit Quiz.audience column, not on whether any
    TestAssignment rows happen to currently exist -- "group" audience with
    zero (or since-removed) assignments means no one has access, rather
    than silently reopening the quiz to everyone the moment its last
    assigned group is unassigned.
    """
    if not quiz.is_active or effective_quiz_status(quiz, _now_naive()) in {"draft", "archived", "ended"}:
        return False
    if quiz.audience != "group":
        return True
    return await eligible_group_assignment(db, user_id, quiz.id) is not None


async def can_user_access_quizzes_bulk(db: AsyncSession, user_id: int, quizzes: list[Quiz]) -> list[Quiz]:
    """Bulk version of can_user_access_quiz() -- filters `quizzes` down to
    the ones this user may see, with exactly ONE extra query total (for
    every group-audience quiz's assignment eligibility combined) instead
    of one query per group quiz. Non-group quizzes cost no query either
    way, same as the single-quiz version."""
    now = _now_naive()
    live = [q for q in quizzes if q.is_active and effective_quiz_status(q, now) not in {"draft", "archived", "ended"}]
    group_quiz_ids = [q.id for q in live if q.audience == "group"]
    eligible = await eligible_group_assignments_bulk(db, user_id, group_quiz_ids, now) if group_quiz_ids else {}
    return [q for q in live if q.audience != "group" or q.id in eligible]


async def require_quiz_access(db: AsyncSession, user_id: int, quiz: Quiz) -> Optional[TestAssignment]:
    if not quiz.is_active or effective_quiz_status(quiz, _now_naive()) in {"draft", "archived", "ended"}:
        from fastapi import HTTPException
        raise HTTPException(403, "This quiz is not currently available")
    if quiz.audience != "group":
        return None
    assignment = await eligible_group_assignment(db, user_id, quiz.id)
    if assignment is None:
        from fastapi import HTTPException
        raise HTTPException(403, "You do not have access to this group quiz")
    return assignment
