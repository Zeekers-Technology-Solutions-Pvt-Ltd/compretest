"""Course / Course-Outcome / Syllabus listing AND authoring.

Added specifically so the AI Question Generator UI (frontend/src/pages/
admin/AdminAiQuestions.jsx) and AI Chat (AdminAiChat.jsx) have something
to populate their Course / Course Outcome / Unit / Topic dropdowns from --
until now, Course/CourseOutcome/SyllabusUnit/SyllabusTopic (app/models/
course.py) were only ever read inside validate_academic_mapping() (app/
services/academic_mapping.py) to re-check an id/code the frontend already
claimed to have, never listed -- and, before the write routes below
existed, never authored from the frontend at all (only seeded/managed
directly in the DB).

Every route here is org-scoped (organization_id only, not scope_owned) --
same "Course is an org-wide resource" reasoning already used in
validate_academic_mapping(): any Admin or Manager in the organization can
see/use/edit any of its courses, not just ones they created. This mirrors
Group's visibility rule (see _get_owned_group_or_404 in app/routers/
admin.py) but deliberately skips scope_owned() itself, since Course has
no owner_id column to scope by -- organization_id is the only ownership
boundary that exists for it.

Every write endpoint below returns the full CourseDetailOut for the
affected course (same shape as GET /admin/courses/{id}), so the frontend
can just replace its local state with the response instead of issuing a
follow-up GET after every mutation.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.core.security import get_admin_user
from app.models.course import Course, CourseOutcome, SyllabusUnit, SyllabusTopic, syllabus_unit_outcomes
from app.models.user import User
from app.schemas.course import (
    CourseOut, CourseDetailOut, CourseCreate, CourseUpdate,
    CourseOutcomeCreate, CourseOutcomeUpdate,
    SyllabusUnitCreate, SyllabusUnitUpdate,
    SyllabusTopicCreate, SyllabusTopicUpdate,
    SyllabusParseRequest, SyllabusParseResponse,
    SyllabusSaveRequest,
)
from app.services.syllabus_parser import (
    parse_syllabus_deterministic,
    parse_syllabus_with_ai,
    validate_and_clean_units,
    normalize_title,
    GeminiQuotaError,
    GeminiTimeoutError,
)

router = APIRouter(prefix="/admin/courses", tags=["Courses (Academic Mapping)"])


async def _get_course_detail_or_404(db: AsyncSession, course_id: int, current_user: User) -> Course:
    """Shared re-fetch used by every write endpoint below to build its
    CourseDetailOut response -- eager-loads outcomes and units/topics in
    one query, same shape/scoping as GET /admin/courses/{id}."""
    result = await db.execute(
        select(Course)
        .where(
            Course.id == course_id,
            Course.organization_id == current_user.organization_id,
        )
        .options(
            selectinload(Course.outcomes),
            selectinload(Course.units).selectinload(SyllabusUnit.topics),
        )
    )
    course = result.scalar_one_or_none()
    if not course:
        raise HTTPException(404, "Course not found")
    return course


# ── Course CRUD ───────────────────────────────────────────

@router.post("", response_model=CourseDetailOut, status_code=201)
async def create_course(
    data: CourseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    if not current_user.organization_id:
        raise HTTPException(400, "Your account isn't attached to an organization")
    if not data.name.strip():
        raise HTTPException(400, "Course name is required")
    course = Course(
        organization_id=current_user.organization_id,
        name=data.name.strip(),
        code=(data.code or "").strip() or None,
        description=data.description,
    )
    db.add(course)
    await db.commit()
    await db.refresh(course)
    return await _get_course_detail_or_404(db, course.id, current_user)


@router.patch("/{course_id}", response_model=CourseDetailOut)
async def update_course(
    course_id: int,
    data: CourseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    course = await _get_course_detail_or_404(db, course_id, current_user)
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Course name can't be empty")
        course.name = name
    if data.code is not None:
        course.code = data.code.strip() or None
    if data.description is not None:
        course.description = data.description
    await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.delete("/{course_id}", status_code=204)
async def delete_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Cascades to every CourseOutcome/SyllabusUnit/SyllabusTopic under
    this course (ON DELETE CASCADE via their course_id/unit_id FKs -- see
    app/models/course.py). Doesn't touch any Question already tagged with
    this course's data (Question.co_code/topic are denormalized strings,
    not FKs -- see app/models/quiz.py), so existing questions/quizzes keep
    their historical academic-mapping labels even after the course itself
    is deleted."""
    course = await _get_course_detail_or_404(db, course_id, current_user)
    await db.delete(course)
    await db.commit()


# ── Course Outcomes ───────────────────────────────────────

@router.post("/{course_id}/outcomes", response_model=CourseDetailOut, status_code=201)
async def create_course_outcome(
    course_id: int,
    data: CourseOutcomeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)  # 404s / org-checks first
    if not data.code.strip():
        raise HTTPException(400, "Outcome code is required")
    outcome = CourseOutcome(
        course_id=course_id,
        code=data.code.strip(),
        description=data.description,
        proficiency_scale=data.proficiency_scale,
        expected_proficiency=data.expected_proficiency,
        expected_attainment=data.expected_attainment,
    )
    db.add(outcome)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"Outcome code '{data.code.strip()}' already exists on this course")
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.patch("/{course_id}/outcomes/{outcome_id}", response_model=CourseDetailOut)
async def update_course_outcome(
    course_id: int,
    outcome_id: int,
    data: CourseOutcomeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    result = await db.execute(
        select(CourseOutcome).where(CourseOutcome.id == outcome_id, CourseOutcome.course_id == course_id)
    )
    outcome = result.scalar_one_or_none()
    if not outcome:
        raise HTTPException(404, "Outcome not found")
    if data.code is not None:
        code = data.code.strip()
        if not code:
            raise HTTPException(400, "Outcome code can't be empty")
        outcome.code = code
    if data.description is not None:
        outcome.description = data.description
    if data.proficiency_scale is not None:
        outcome.proficiency_scale = data.proficiency_scale
    if data.expected_proficiency is not None:
        outcome.expected_proficiency = data.expected_proficiency
    if data.expected_attainment is not None:
        outcome.expected_attainment = data.expected_attainment
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"Outcome code '{data.code}' already exists on this course")
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.delete("/{course_id}/outcomes/{outcome_id}", response_model=CourseDetailOut)
async def delete_course_outcome(
    course_id: int,
    outcome_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    result = await db.execute(
        select(CourseOutcome).where(CourseOutcome.id == outcome_id, CourseOutcome.course_id == course_id)
    )
    outcome = result.scalar_one_or_none()
    if not outcome:
        raise HTTPException(404, "Outcome not found")
    await db.delete(outcome)
    await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


# ── Syllabus Units ────────────────────────────────────────

@router.post("/{course_id}/units", response_model=CourseDetailOut, status_code=201)
async def create_syllabus_unit(
    course_id: int,
    data: SyllabusUnitCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    if not data.title.strip():
        raise HTTPException(400, "Unit title is required")
    unit = SyllabusUnit(course_id=course_id, unit_no=data.unit_no, title=data.title.strip())
    db.add(unit)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"Unit {data.unit_no} already exists on this course")
    if data.co_ids:
        await _set_unit_outcomes(db, course_id, unit, data.co_ids)
        await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.patch("/{course_id}/units/{unit_id}", response_model=CourseDetailOut)
async def update_syllabus_unit(
    course_id: int,
    unit_id: int,
    data: SyllabusUnitUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    unit = await _get_unit_or_404(db, course_id, unit_id)
    if data.unit_no is not None:
        unit.unit_no = data.unit_no
    if data.title is not None:
        title = data.title.strip()
        if not title:
            raise HTTPException(400, "Unit title can't be empty")
        unit.title = title
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"Unit {data.unit_no} already exists on this course")
    if data.co_ids is not None:
        await _set_unit_outcomes(db, course_id, unit, data.co_ids)
        await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.delete("/{course_id}/units/{unit_id}", response_model=CourseDetailOut)
async def delete_syllabus_unit(
    course_id: int,
    unit_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Cascades to every SyllabusTopic under this unit (ON DELETE CASCADE
    via SyllabusTopic.unit_id -- see app/models/course.py)."""
    await _get_course_detail_or_404(db, course_id, current_user)
    unit = await _get_unit_or_404(db, course_id, unit_id)
    await db.delete(unit)
    await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


# ── Syllabus Topics ───────────────────────────────────────

@router.post("/{course_id}/units/{unit_id}/topics", response_model=CourseDetailOut, status_code=201)
async def create_syllabus_topic(
    course_id: int,
    unit_id: int,
    data: SyllabusTopicCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    await _get_unit_or_404(db, course_id, unit_id)
    if not data.title.strip():
        raise HTTPException(400, "Topic title is required")
    topic = SyllabusTopic(unit_id=unit_id, title=data.title.strip(), description=data.description)
    db.add(topic)
    await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.patch("/{course_id}/units/{unit_id}/topics/{topic_id}", response_model=CourseDetailOut)
async def update_syllabus_topic(
    course_id: int,
    unit_id: int,
    topic_id: int,
    data: SyllabusTopicUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    await _get_unit_or_404(db, course_id, unit_id)
    result = await db.execute(
        select(SyllabusTopic).where(SyllabusTopic.id == topic_id, SyllabusTopic.unit_id == unit_id)
    )
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(404, "Topic not found")
    if data.title is not None:
        title = data.title.strip()
        if not title:
            raise HTTPException(400, "Topic title can't be empty")
        topic.title = title
    if data.description is not None:
        topic.description = data.description
    await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


@router.delete("/{course_id}/units/{unit_id}/topics/{topic_id}", response_model=CourseDetailOut)
async def delete_syllabus_topic(
    course_id: int,
    unit_id: int,
    topic_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    await _get_course_detail_or_404(db, course_id, current_user)
    await _get_unit_or_404(db, course_id, unit_id)
    result = await db.execute(
        select(SyllabusTopic).where(SyllabusTopic.id == topic_id, SyllabusTopic.unit_id == unit_id)
    )
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(404, "Topic not found")
    await db.delete(topic)
    await db.commit()
    return await _get_course_detail_or_404(db, course_id, current_user)


# ── Syllabus Import / Parse ───────────────────────────────────────────

@router.post("/{course_id}/syllabus/parse", response_model=SyllabusParseResponse)
async def parse_syllabus(
    course_id: int,
    data: SyllabusParseRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Parses pasted syllabus text into a Unit -> Topic preview. Never
    writes to the database -- see POST .../syllabus/save for that, once
    the admin has reviewed/edited this preview.

    Always runs the deterministic parser first (see
    app/services/syllabus_parser.py). If use_ai=True, that deterministic
    result is passed to Gemini as a hint for refining topic extraction --
    on any AI failure (quota, timeout, malformed response, missing SDK/
    key) this falls back to the deterministic result with a warning
    instead of failing the request, since the admin can still review/edit
    a deterministic preview.
    """
    await _get_course_detail_or_404(db, course_id, current_user)  # 404s / org-checks first

    text = (data.text or "").strip()
    if not text:
        raise HTTPException(400, "Syllabus text is required")

    units, warnings = parse_syllabus_deterministic(text)
    if not units:
        raise HTTPException(400, "Could not detect any syllabus units in the supplied text")

    used_ai = False
    if data.use_ai:
        try:
            units, ai_warnings = await parse_syllabus_with_ai(units)
            warnings += ai_warnings
            used_ai = True
        except GeminiQuotaError:
            warnings.append("AI parsing quota exceeded -- showing deterministic parsing instead")
        except GeminiTimeoutError:
            warnings.append("AI parsing timed out -- showing deterministic parsing instead")
        except Exception as exc:  # missing package/key, malformed response, etc.
            logger_msg = str(exc) or exc.__class__.__name__
            warnings.append(f"AI parsing failed ({logger_msg}) -- showing deterministic parsing instead")

    units, val_warnings = validate_and_clean_units(units)
    warnings += val_warnings

    return SyllabusParseResponse(units=units, warnings=warnings, used_ai=used_ai)


@router.post("/{course_id}/syllabus/save", response_model=CourseDetailOut)
async def save_syllabus(
    course_id: int,
    data: SyllabusSaveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Persists an admin-reviewed syllabus-import preview (see POST
    .../syllabus/parse). Units are matched/updated by unit_no (an existing
    unit_no updates that unit's title in place and adds any new topics to
    it; an unseen unit_no creates a new unit) -- existing units/topics not
    mentioned in `data.units` are left untouched, so this can be called
    repeatedly (e.g. re-importing an updated syllabus) without wiping
    manually-added units/topics.

    Topic titles are deduplicated per-unit using the same
    normalize_title() as the parser (Requirement 10) against BOTH the
    unit's existing topics and the incoming batch, so re-running an import
    never creates duplicate topics.
    """
    course = await _get_course_detail_or_404(db, course_id, current_user)

    if not data.units:
        raise HTTPException(400, "No units to save")

    units_by_no = {u.unit_no: u for u in course.units}

    for u_in in data.units:
        title = (u_in.title or "").strip()
        if not title:
            continue

        unit = units_by_no.get(u_in.unit_no)
        if unit is not None:
            unit.title = title
            seen_norms = {normalize_title(t.title) for t in unit.topics}
        else:
            unit = SyllabusUnit(course_id=course_id, unit_no=u_in.unit_no, title=title)
            db.add(unit)
            try:
                await db.flush()  # need unit.id before attaching topics below
            except IntegrityError:
                await db.rollback()
                raise HTTPException(409, f"Unit {u_in.unit_no} already exists on this course")
            units_by_no[u_in.unit_no] = unit
            seen_norms = set()

        for t_title in u_in.topics:
            t_title = (t_title or "").strip()
            if not t_title:
                continue
            norm = normalize_title(t_title)
            if norm in seen_norms:
                continue
            seen_norms.add(norm)
            db.add(SyllabusTopic(unit_id=unit.id, title=t_title))

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Conflicting unit numbers -- refresh and try again")

    return await _get_course_detail_or_404(db, course_id, current_user)


async def _set_unit_outcomes(db: AsyncSession, course_id: int, unit: SyllabusUnit, co_ids: list[int]) -> None:
    """Replaces `unit`'s CO mapping wholesale with `co_ids` -- ids that
    don't belong to this course (wrong course/org, or just don't exist)
    are silently dropped rather than raising, same tolerance the rest of
    this module gives optional list-ish fields. Writes straight to the
    syllabus_unit_outcomes junction table instead of going through the
    ORM's `unit.outcomes` collection: that relationship is lazy="selectin"
    for reads, but assigning through it here would need SQLAlchemy to
    lazily load the *current* collection first to diff it, which
    AsyncSession can't do as an implicit (un-awaited) load.

    Caller is responsible for committing afterwards -- this only executes
    the delete+insert, it doesn't commit on its own, so it can be composed
    with whatever other changes (title, unit_no, ...) the caller already
    made in the same request.
    """
    await db.execute(delete(syllabus_unit_outcomes).where(syllabus_unit_outcomes.c.unit_id == unit.id))
    if co_ids:
        result = await db.execute(
            select(CourseOutcome.id).where(
                CourseOutcome.course_id == course_id,
                CourseOutcome.id.in_(co_ids),
            )
        )
        valid_ids = [row[0] for row in result.all()]
        if valid_ids:
            await db.execute(
                insert(syllabus_unit_outcomes),
                [{"unit_id": unit.id, "course_outcome_id": cid} for cid in valid_ids],
            )


async def _get_unit_or_404(db: AsyncSession, course_id: int, unit_id: int) -> SyllabusUnit:
    """Looks the unit up scoped to course_id (already org-checked by the
    caller via _get_course_detail_or_404) so a unit id from a different
    course/org can never be targeted."""
    result = await db.execute(
        select(SyllabusUnit).where(SyllabusUnit.id == unit_id, SyllabusUnit.course_id == course_id)
    )
    unit = result.scalar_one_or_none()
    if not unit:
        raise HTTPException(404, "Unit not found")
    return unit


@router.get("", response_model=list[CourseOut])
async def list_courses(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Every course in the admin's organization -- powers the Course
    dropdown's option list. No detail (outcomes/units) here; fetch that
    lazily per-course via GET /admin/courses/{id} once one is picked."""
    if current_user.organization_id is None:
        return []
    result = await db.execute(
        select(Course)
        .where(Course.organization_id == current_user.organization_id)
        .order_by(Course.name)
    )
    return result.scalars().all()


@router.get("/{course_id}", response_model=CourseDetailOut)
async def get_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Full detail for one course -- its Course Outcomes (CO dropdown +
    description) and its Units, each with their Topics nested (Unit ->
    Topic cascade). Loaded eagerly in one query since the generator form
    needs all of it as soon as a course is selected."""
    result = await db.execute(
        select(Course)
        .where(
            Course.id == course_id,
            Course.organization_id == current_user.organization_id,
        )
        .options(
            selectinload(Course.outcomes),
            selectinload(Course.units).selectinload(SyllabusUnit.topics),
        )
    )
    course = result.scalar_one_or_none()
    if not course:
        raise HTTPException(404, "Course not found")
    return course
