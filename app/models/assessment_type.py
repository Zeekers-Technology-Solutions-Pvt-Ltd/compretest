"""Admin-managed Assessment Types (CAT1, CAT2, OCR, MODEL, TERMINAL, ...).

Until now this was a hardcoded list on the frontend only (ASSESSMENT_TYPES
in AdminAiQuestions.jsx / AdminAiChat.jsx) with no backing table -- an
admin couldn't add/rename/remove one without a code change. This table
makes it an org-scoped, admin-CRUD-able resource, same "Course is an
org-wide resource" pattern as app/models/course.py: any Admin or Manager
in the organization can see/use/edit any of its assessment types, not
just ones they created.

AIGenerateRequest.assessment_type (app/schemas/ai_quiz.py) is still just a
free string stamped onto AIQuestionBatch/Question -- it is NOT a foreign
key to this table. Renaming/deleting an AssessmentType row here never
touches previously-generated batches/questions, which keep whatever
string they were stamped with (same "denormalized label, not an FK"
convention already used for Question.co_code/topic -- see
app/routers/courses.py's delete_course docstring). This table exists
purely so validate_academic_mapping() (app/services/academic_mapping.py)
has something to check a request's assessment_type against, and so the
admin has somewhere to manage the list from.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from app.database import Base
from app.models.organization import now_ist


class AssessmentType(Base):
    __tablename__ = "assessment_types"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=now_ist, nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_assessment_type_org_name"),
    )
