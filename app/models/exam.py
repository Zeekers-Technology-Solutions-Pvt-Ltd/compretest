"""Exam taxonomy — ExamCategory / Exam / ExamSubject.

Sits alongside Course/SyllabusUnit/SyllabusTopic (app/models/course.py).
Two kinds of row share this one table, distinguished by organization_id:

- organization_id IS NULL -> the shared, platform-wide catalog (JEE,
  NEET, CAT...). Only a Super Admin can create/edit these (see
  get_super_admin_user-gated /admin/exams routes in
  app/routers/admin.py). This is what /exams, /exams/{examSlug},
  /exams/{examSlug}/{subjectSlug} browse publicly.
- organization_id IS NOT NULL -> one Organization's own exam (e.g. a
  college's internal entrance test), visible/editable only by that
  org's Admin/Manager and never shown on the public /exams catalog.

Quiz.exam_id / exam_subject_id / paper_type (see app/models/quiz.py) can
point at either kind. Nothing here changes grading, attempts, or
proctoring — a Quiz tagged with an exam is still scored exactly like any
other Quiz.
"""
import enum
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, ForeignKey, DateTime,
    Enum as SAEnum, UniqueConstraint, Index,
)
from sqlalchemy.orm import relationship

from app.database import Base
from app.models.quiz import now_ist


class ExamCategoryEnum(str, enum.Enum):
    education = "education"    # JEE, NEET, CUET, GATE, CAT, CLAT, TANCET...
    government = "government"  # TNPSC, UPSC, SSC, IBPS, SBI, RRB, TET/TRB...
    interview = "interview"    # interview preparation, aptitude, placement tests
    school = "school"          # school boards, olympiads, unit tests
    college = "college"        # university semester / internal exams
    professional = "professional"  # certifications, corporate assessments
    other = "other"


class Exam(Base):
    """One entrance/recruitment exam, e.g. NEET, TNPSC Group 2."""
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True)
    # NOT globally unique -- see __table_args__ below. Two different
    # organizations must each be free to slug their own private exam
    # "cat1"/"midterm"/etc without colliding with each other; only the
    # shared platform catalog (organization_id IS NULL) needs a slug to be
    # globally unique, since that's the one namespace the public /exams/*
    # routes resolve by slug alone.
    slug = Column(String, nullable=False, index=True)  # "neet"
    # NULL -> shared platform catalog (Super Admin only). Set -> this one
    # Organization's own private exam (see module docstring above).
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String, nullable=False)                            # "NEET"
    full_name = Column(String, nullable=True)  # "National Eligibility cum Entrance Test"
    category = Column(SAEnum(ExamCategoryEnum), nullable=False)
    # Public-page content -- what the /exams/{slug} landing page shows.
    description = Column(Text, nullable=True)
    syllabus_text = Column(Text, nullable=True)
    exam_pattern_text = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    order_index = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=now_ist)

    subjects = relationship(
        "ExamSubject", back_populates="exam",
        cascade="all, delete-orphan", order_by="ExamSubject.order_index",
    )

    __table_args__ = (
        # Platform catalog (organization_id IS NULL): slug must be globally
        # unique -- this is the namespace /exams/{slug} resolves against.
        Index(
            "uq_exam_catalog_slug", "slug", unique=True,
            postgresql_where=organization_id.is_(None),
        ),
        # Each organization's own exams: slug unique within that org only
        # -- two different orgs can both have an exam slugged "cat1" without
        # colliding (see module docstring: org-scoped rows are private).
        Index(
            "uq_exam_org_slug", "organization_id", "slug", unique=True,
            postgresql_where=organization_id.isnot(None),
        ),
    )


class ExamSubject(Base):
    """Physics/Chemistry/Biology for NEET, or an exam-specific section for
    TNPSC. Slug is unique per-exam, not globally (two exams can each have
    a 'physics' subject)."""
    __tablename__ = "exam_subjects"

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    slug = Column(String, nullable=False)   # "physics"
    name = Column(String, nullable=False)   # "Physics"
    order_index = Column(Integer, default=0, nullable=False)

    exam = relationship("Exam", back_populates="subjects")

    __table_args__ = (
        UniqueConstraint("exam_id", "slug", name="uq_exam_subject_slug"),
    )
