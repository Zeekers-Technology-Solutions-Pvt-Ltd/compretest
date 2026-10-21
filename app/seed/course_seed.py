"""
Seed a sample Course (with its SyllabusUnits/SyllabusTopics and
CourseOutcomes) from the sample data file (app/seed/course_seed_data.json).

The data file is a plain content export -- title, units, topics, course
outcomes and which units each CO maps to -- with no organization_id or
any other DB-specific field, so it can be edited by a non-developer
(e.g. copy-pasted from a syllabus) without touching this script.

This script maps that content onto the real schema in app/models/course.py:
  - course          -> Course (name=title, code, description)
  - units[]         -> SyllabusUnit (unit_no, title), each linked back
                        to the Course
  - units[].topics[] -> SyllabusTopic (title) under its SyllabusUnit
  - course_outcomes[] -> CourseOutcome (code=co_no, description)
  - course_outcomes[].mapped_units -> rows in the syllabus_unit_outcomes
                        junction table, written directly (not through the
                        ORM's lazy="selectin" collections), same as
                        app/routers/courses.py does -- see the comment on
                        syllabus_unit_outcomes in app/models/course.py.

Course.credits / Course.duration_weeks in the JSON are NOT persisted --
there's no such column on Course yet, they're just left in the source
file for reference.

Idempotent -- safe to re-run (matches every other file in app/seed/):
  - Course matched on (organization_id, code) if code is set, else
    (organization_id, name).
  - SyllabusUnit matched on (course_id, unit_no); its title is updated
    in place if the JSON title differs.
  - SyllabusTopic matched on (unit_id, title) -- no dedicated unique
    constraint on this table, so re-running never duplicates topics as
    long as titles are unchanged.
  - CourseOutcome matched on (course_id, code) -- matches the table's
    own uq_course_outcome_course_code constraint.
  - unit<->outcome links matched on (unit_id, course_outcome_id) before
    inserting.

The Course is created under the Organization identified by ORG_SLUG
below (defaults to "tce", the org created by organization_seed.py --
run that first if you haven't).

Usage:
    python -m app.seed.course_seed
"""
import asyncio
import json
import selectors
from pathlib import Path

from sqlalchemy import select, insert

from app.database import AsyncSessionLocal
from app.models.organization import Organization
from app.models.course import (
    Course,
    CourseOutcome,
    SyllabusUnit,
    SyllabusTopic,
    syllabus_unit_outcomes,
)

DATA_FILE = Path(__file__).parent / "course_seed_data.json"

# Slug of the Organization this course belongs to -- see
# app/seed/organization_seed.py for how "tce" was created.
ORG_SLUG = "kct-ece"


def _load_course_data() -> dict:
    with open(DATA_FILE, "r", encoding="utf-8") as fh:
        return json.load(fh)


async def _get_organization(session) -> Organization:
    result = await session.execute(select(Organization).where(Organization.slug == ORG_SLUG))
    org = result.scalar_one_or_none()
    if not org:
        raise RuntimeError(
            f"No organization with slug={ORG_SLUG!r}. Run "
            "`python -m app.seed.organization_seed` first, or change "
            "ORG_SLUG in this script to an existing organization's slug."
        )
    return org


async def _get_or_create_course(session, org: Organization, course_data: dict) -> tuple[Course, bool]:
    code = course_data.get("code")
    name = course_data["title"]

    if code:
        result = await session.execute(
            select(Course).where(Course.organization_id == org.id, Course.code == code)
        )
    else:
        result = await session.execute(
            select(Course).where(Course.organization_id == org.id, Course.name == name)
        )
    course = result.scalar_one_or_none()
    if course:
        return course, False

    course = Course(
        organization_id=org.id,
        name=name,
        code=code,
        description=course_data.get("description"),
    )
    session.add(course)
    await session.flush()
    return course, True


async def _get_or_create_unit(session, course: Course, unit_data: dict) -> tuple[SyllabusUnit, bool]:
    unit_no = unit_data["unit_no"]
    result = await session.execute(
        select(SyllabusUnit).where(SyllabusUnit.course_id == course.id, SyllabusUnit.unit_no == unit_no)
    )
    unit = result.scalar_one_or_none()
    if unit:
        if unit.title != unit_data["title"]:
            unit.title = unit_data["title"]
        return unit, False

    unit = SyllabusUnit(course_id=course.id, unit_no=unit_no, title=unit_data["title"])
    session.add(unit)
    await session.flush()
    return unit, True


async def _get_or_create_topic(session, unit: SyllabusUnit, title: str) -> bool:
    result = await session.execute(
        select(SyllabusTopic).where(SyllabusTopic.unit_id == unit.id, SyllabusTopic.title == title)
    )
    if result.scalar_one_or_none():
        return False

    session.add(SyllabusTopic(unit_id=unit.id, title=title))
    return True


async def _get_or_create_outcome(session, course: Course, co_data: dict) -> tuple[CourseOutcome, bool]:
    code = co_data["co_no"]
    result = await session.execute(
        select(CourseOutcome).where(CourseOutcome.course_id == course.id, CourseOutcome.code == code)
    )
    outcome = result.scalar_one_or_none()
    if outcome:
        if outcome.description != co_data.get("description"):
            outcome.description = co_data.get("description")
        return outcome, False

    outcome = CourseOutcome(
        course_id=course.id,
        code=code,
        description=co_data.get("description"),
    )
    session.add(outcome)
    await session.flush()
    return outcome, True


async def _link_unit_outcome(session, unit: SyllabusUnit, outcome: CourseOutcome) -> bool:
    result = await session.execute(
        select(syllabus_unit_outcomes).where(
            syllabus_unit_outcomes.c.unit_id == unit.id,
            syllabus_unit_outcomes.c.course_outcome_id == outcome.id,
        )
    )
    if result.first():
        return False

    await session.execute(
        insert(syllabus_unit_outcomes).values(unit_id=unit.id, course_outcome_id=outcome.id)
    )
    return True


async def seed_course_sample():
    data = _load_course_data()

    async with AsyncSessionLocal() as session:
        try: 
            org = await _get_organization(session)
            course, course_created = await _get_or_create_course(session, org, data["course"])

            units_by_no = {}
            units_created = topics_created = 0
            for unit_data in data.get("units", []):
                unit, created = await _get_or_create_unit(session, course, unit_data)
                units_by_no[unit_data["unit_no"]] = unit
                units_created += int(created)
                for topic_title in unit_data.get("topics", []):
                    topics_created += int(await _get_or_create_topic(session, unit, topic_title))

            outcomes_created = links_created = 0
            for co_data in data.get("course_outcomes", []):
                outcome, created = await _get_or_create_outcome(session, course, co_data)
                outcomes_created += int(created)
                for unit_no in co_data.get("mapped_units", []):
                    unit = units_by_no.get(unit_no)
                    if unit is None:
                        print(f"  ⚠️  {co_data['co_no']} maps to unit_no={unit_no}, which isn't in this file -- skipped")
                        continue
                    links_created += int(await _link_unit_outcome(session, unit, outcome))

            await session.commit()

            print("=" * 50)
            print("COURSE SAMPLE SEED COMPLETED")
            print("=" * 50)
            print(f"Organization: {org.name!r} (slug={org.slug})")
            print(f"Course: {course.name!r} (id={course.id}, {'created' if course_created else 'already existed'})")
            print(f"Units created: {units_created} / {len(data.get('units', []))}")
            print(f"Topics created: {topics_created}")
            print(f"Course outcomes created: {outcomes_created} / {len(data.get('course_outcomes', []))}")
            print(f"Unit<->outcome links created: {links_created}")

        except Exception as exc:
            await session.rollback()
            print("SEED FAILED")
            print(exc)
            raise


if __name__ == "__main__":
    asyncio.run(
        seed_course_sample(),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )
