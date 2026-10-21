from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Integer, String, Text, DateTime, Float, ForeignKey, UniqueConstraint, Table
from sqlalchemy.orm import relationship

from app.database import Base

IST = ZoneInfo("Asia/Kolkata")


def now_ist():
    return datetime.now(IST).replace(tzinfo=None)


class Course(Base):
    """An academic course belonging to an Organization (college/company).

    Deliberately minimal for now -- just enough to tag/organize quizzes by
    course later (e.g. a future Quiz.course_id) without committing to that
    relationship yet. organization_id is required (unlike the denormalized,
    nullable organization_id columns on Quiz/Question/etc., which exist for
    migration-safety on already-populated tables) since Course is a brand
    new table with no legacy rows to backfill.
    """

    __tablename__ = "courses"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    code = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=now_ist, nullable=False)
    updated_at = Column(DateTime, default=now_ist, onupdate=now_ist, nullable=False)

    organization = relationship("Organization", back_populates="courses")
    outcomes = relationship(
        "CourseOutcome",
        back_populates="course",
        cascade="all, delete-orphan",
        order_by="CourseOutcome.code",
    )
    units = relationship(
        "SyllabusUnit",
        back_populates="course",
        cascade="all, delete-orphan",
        order_by="SyllabusUnit.unit_no",
    )


class CourseOutcome(Base):
    """A Course Outcome (CO1, CO2, ...) under an OBE-style attainment model.

    proficiency_scale is the maximum point on the rubric this CO is graded
    against (e.g. 3 for a 1-3 scale) -- expected_proficiency is the target
    score on that same scale a student should reach, and
    expected_attainment is the target percentage of students who should
    meet expected_proficiency. None of the three are enforced here; they're
    just the targets a future attainment-calculation feature compares
    actual results against.
    """

    __tablename__ = "course_outcomes"

    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    code = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    proficiency_scale = Column(Integer, nullable=False, default=3, server_default="3")
    expected_proficiency = Column(Float, nullable=True)
    expected_attainment = Column(Float, nullable=True)
    created_at = Column(DateTime, default=now_ist, nullable=False)

    course = relationship("Course", back_populates="outcomes")
    # Many-to-many with SyllabusUnit -- a CO commonly spans several units
    # (and a unit can serve several COs), so this is a real junction table
    # rather than a single FK either direction. lazy="selectin" so every
    # read of a CourseOutcome/SyllabusUnit always has the other side
    # populated without callers needing to remember a selectinload()
    # option -- these are small collections, so the extra query is cheap.
    units = relationship(
        "SyllabusUnit",
        secondary="syllabus_unit_outcomes",
        back_populates="outcomes",
        order_by="SyllabusUnit.unit_no",
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("course_id", "code", name="uq_course_outcome_course_code"),
    )


# Junction table for CourseOutcome <-> SyllabusUnit (see both relationships
# above/below). Plain Table, not a mapped class -- nothing beyond the two
# FKs is ever stored per mapping, so there's no need for an ORM entity of
# its own; app/routers/courses.py writes to it directly (delete+insert)
# rather than through the ORM collections, since assigning through a
# lazy="selectin" collection mid-request would need an implicit lazy load
# that AsyncSession can't perform without an explicit await.
syllabus_unit_outcomes = Table(
    "syllabus_unit_outcomes",
    Base.metadata,
    Column("unit_id", Integer, ForeignKey("syllabus_units.id", ondelete="CASCADE"), primary_key=True),
    Column("course_outcome_id", Integer, ForeignKey("course_outcomes.id", ondelete="CASCADE"), primary_key=True),
)


class SyllabusUnit(Base):
    """One unit ('Unit 1', 'Unit 2', ...) of a Course's syllabus.

    Purely structural for now -- just the unit number and title, so a
    syllabus can be entered/edited manually. PDF parsing / AI extraction
    into these rows is a separate, later feature.
    """

    __tablename__ = "syllabus_units"

    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_no = Column(Integer, nullable=False)
    title = Column(String, nullable=False)

    course = relationship("Course", back_populates="units")
    topics = relationship(
        "SyllabusTopic",
        back_populates="unit",
        cascade="all, delete-orphan",
        order_by="SyllabusTopic.id",
    )
    outcomes = relationship(
        "CourseOutcome",
        secondary=syllabus_unit_outcomes,
        back_populates="units",
        order_by="CourseOutcome.code",
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("course_id", "unit_no", name="uq_syllabus_unit_course_unit_no"),
    )

    @property
    def co_codes(self):
        """CO codes mapped to this unit (e.g. ['CO1', 'CO2']) -- lets the AI
        Question Generator's per-row CO dropdown (AdminAiQuestions.jsx)
        only offer COs actually mapped to whichever unit that row has
        selected, instead of every CO on the course regardless of unit."""
        return [o.code for o in self.outcomes]


class SyllabusTopic(Base):
    """One topic within a SyllabusUnit."""

    __tablename__ = "syllabus_topics"

    id = Column(Integer, primary_key=True, index=True)
    unit_id = Column(Integer, ForeignKey("syllabus_units.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)

    unit = relationship("SyllabusUnit", back_populates="topics")
