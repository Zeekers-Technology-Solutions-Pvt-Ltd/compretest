"""DB-backed validation for the optional academic-mapping fields on
AIGenerateRequest (course_id, co_code, topic, assessment_type) -- see
app/schemas/ai_quiz.py.

k_level is NOT re-validated here: it's a fixed-choice field already
checked at the schema layer (AIGenerateRequest's own field_validator), so
by the time a request reaches this module it's already known-good or the
request never got this far. course_id/co_code/topic/assessment_type are
different -- they reference rows that can be created, renamed, or
deleted by an admin (assessment_type via app/routers/assessment_types.py,
the rest via app/routers/courses.py), so "does this string/id match what's
actually in the DB right now" can only be answered here, not at parse
time. The frontend's values are never trusted as-is; every check below
re-queries the database.

Called from app/routers/ai_admin.py, before Gemini is ever invoked, so an
invalid course_id/co_code/topic combination fails fast with a 400 instead
of burning a generation call. The Course name and CourseOutcome
description resolved along the way are returned so the caller can hand
them straight to the prompt builder (see
app/services/ai_question_generator.py) without a second round-trip to
the DB.
"""
from typing import Optional, TypedDict

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assessment_type import AssessmentType
from app.models.course import Course, CourseOutcome, SyllabusTopic, SyllabusUnit
from app.models.user import User
from app.schemas.ai_quiz import AIGenerateRequest


class AcademicContext(TypedDict, total=False):
    course_name: Optional[str]
    co_description: Optional[str]


async def validate_academic_mapping(
    db: AsyncSession,
    data: AIGenerateRequest,
    current_user: User,
) -> AcademicContext:
    """Raises HTTPException(400) if course_id/co_code/topic don't check out
    against the DB. A request that sends none of the three is a no-op --
    existing callers that never send these optional fields see no change
    in behavior, and get back an empty AcademicContext.

    Returns an AcademicContext with whatever names/descriptions were
    resolved along the way (course_name, co_description) for the caller to
    pass into prompt construction.
    """
    context: AcademicContext = {}

    if data.course_id is None and data.co_code is None and data.topic is None and data.assessment_type is None:
        return context

    course: Optional[Course] = None
    if data.course_id is not None:
        # Course is an org-wide resource (no owner_id, unlike
        # Quiz/Question/Group) -- both Admin and Manager roles in the same
        # organization can use any course belonging to it, so this checks
        # organization_id only, not scope_owned().
        course = (
            await db.execute(
                select(Course).where(
                    Course.id == data.course_id,
                    Course.organization_id == current_user.organization_id,
                )
            )
        ).scalar_one_or_none()
        if not course:
            raise HTTPException(400, f"course_id {data.course_id} does not exist")
        context["course_name"] = course.name

    if data.co_code is not None:
        if course is None:
            raise HTTPException(400, "course_id is required to validate co_code")
        co = (
            await db.execute(
                select(CourseOutcome).where(
                    CourseOutcome.course_id == course.id,
                    CourseOutcome.code == data.co_code,
                )
            )
        ).scalar_one_or_none()
        if not co:
            raise HTTPException(
                400, f"co_code '{data.co_code}' does not belong to course {course.id}"
            )
        context["co_description"] = co.description

    if data.topic is not None:
        if course is None:
            raise HTTPException(400, "course_id is required to validate topic")
        topic_row = (
            await db.execute(
                select(SyllabusTopic)
                .join(SyllabusUnit, SyllabusTopic.unit_id == SyllabusUnit.id)
                .where(
                    SyllabusUnit.course_id == course.id,
                    SyllabusTopic.title == data.topic,
                )
            )
        ).scalar_one_or_none()
        if not topic_row:
            raise HTTPException(
                400, f"topic '{data.topic}' does not belong to course {course.id}"
            )

    if data.assessment_type is not None:
        # Assessment Type used to be a fixed, hardcoded set checked at the
        # schema layer (AIGenerateRequest's own field_validator). Now that
        # it's an admin-CRUD-able, org-scoped list (see
        # app/models/assessment_type.py / app/routers/assessment_types.py),
        # the check has to happen here instead -- against whatever this
        # organization currently has, not a value baked in at import time.
        at = (
            await db.execute(
                select(AssessmentType).where(
                    AssessmentType.organization_id == current_user.organization_id,
                    AssessmentType.name == data.assessment_type,
                )
            )
        ).scalar_one_or_none()
        if not at:
            raise HTTPException(
                400, f"assessment_type '{data.assessment_type}' is not defined for your organization"
            )

    return context
