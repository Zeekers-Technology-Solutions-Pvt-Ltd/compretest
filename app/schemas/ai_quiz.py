"""Schemas for the Admin AI Question Generator (app/routers/ai_admin.py).

Flow: POST /admin/ai/generate calls Gemini, validates every question it
returns through the same validate_question_data() used everywhere else
(see app/services/question_types.py), and saves each one as a Question
row with status="draft" grouped under one AIQuestionBatch. The admin then
edits/deletes/adds drafts and approves them (individually or as a whole
batch) before they can be picked up by the normal Question Bank / "add to
quiz" flows -- see the status="approved" filter added to
GET /admin/question-bank in app/routers/admin.py.
"""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.models.quiz import DifficultyLevel, QuestionType
from app.schemas.quiz import QuestionCreate, QuestionOutWithAnswer

ALL_QUESTION_TYPES = {t.value for t in QuestionType}

# Bloom's/Knowledge levels accepted on AIGenerateRequest.k_level. Initial
# fixed set -- not yet the full K-level/assessment-type matrix, just enough
# to tag a generation request. K6 (Create) is included because the Exam
# Paper Builder's K-level picker offers all six Bloom's levels; without it
# a K6 selection would be silently dropped by the request validators.
ALLOWED_K_LEVELS = {"K1", "K2", "K3", "K4", "K5", "K6"}

# Assessment types accepted on AIGenerateRequest.assessment_type used to
# be a fixed set here too, same as ALLOWED_K_LEVELS above. They're now an
# admin-CRUD-able, org-scoped list instead (see app/models/assessment_type.py
# / app/routers/assessment_types.py) -- there's no fixed set left to check
# against at this layer, since "valid" now depends on which organization
# is asking. See _validate_assessment_type below and
# validate_academic_mapping() in app/services/academic_mapping.py, which
# does the actual DB-backed check once organization_id is available.


class AIGenerateRequest(BaseModel):
    subject: str
    difficulty: DifficultyLevel
    question_count: int = Field(ge=1, le=50)
    question_types: List[str]
    # Optional -- stamped onto every generated question's `category` field
    # so they can be filtered/grouped in the bank later. Falls back to
    # `subject` when omitted.
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)

    # ── Academic mapping (OBE) additions ──
    # Optional context for which Course/syllabus-unit/outcome/K-level/
    # assessment this generation request is for. Stamped onto the Gemini
    # prompt (see _academic_context_block/_build_prompt/_build_stream_prompt
    # in app/services/ai_question_generator.py) and onto the generated
    # questions/batch row (see app/routers/ai_admin.py). course_id/co_code/
    # topic are re-validated against the DB (Course/CourseOutcome/
    # SyllabusTopic) in app/services/academic_mapping.py before generation
    # runs -- the frontend's values are never trusted as-is.
    course_id: Optional[int] = None
    topic: Optional[str] = None
    co_code: Optional[str] = None
    k_level: Optional[str] = None
    assessment_type: Optional[str] = None
    # Marks/points per generated question -- stamped onto the prompt (so
    # Gemini can target its distractors/scope to a 1-mark vs 5-mark
    # question) and onto every generated QuestionCreate.points. None (the
    # default) leaves QuestionCreate.points at its own default (1), same
    # behaviour as before this field existed.
    marks: Optional[float] = Field(default=None, gt=0)

    # Free-text guidance appended to the prompt -- used by the Exam Paper
    # Builder (app/routers/paper_templates.py) to tell the model which exam
    # and paper section a question is for, the style to imitate and which
    # questions it must NOT repeat. Pure prompt text: never stored on the
    # question/batch and never trusted for anything but wording. None (the
    # default) leaves the prompt exactly as it was before this field existed.
    paper_context: Optional[str] = Field(default=None, max_length=6000)

    # Optional -- when set, this generation's questions are appended to an
    # existing AIQuestionBatch (owned by the requesting admin) instead of
    # creating a new one. Lets the admin UI's per-row "Unit / topic
    # allocation" loop fire one generation call per row while all of them
    # land in a single batch/draft group. Re-validated as an owned batch
    # in the router before use -- never trusted as-is.
    batch_id: Optional[int] = None

    @field_validator("subject")
    @classmethod
    def _subject_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Subject is required")
        return v

    @field_validator("question_types")
    @classmethod
    def _validate_types(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("At least one question type must be selected")
        unknown = set(v) - ALL_QUESTION_TYPES
        if unknown:
            raise ValueError(f"Unknown question type(s): {', '.join(sorted(unknown))}")
        return list(dict.fromkeys(v))  # de-dup, preserve requested order

    @field_validator("k_level")
    @classmethod
    def _validate_k_level(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip().upper()
        if v not in ALLOWED_K_LEVELS:
            raise ValueError(f"Unknown k_level '{v}' -- expected one of {', '.join(sorted(ALLOWED_K_LEVELS))}")
        return v

    @field_validator("assessment_type")
    @classmethod
    def _normalize_assessment_type(cls, v: Optional[str]) -> Optional[str]:
        # Only normalizes shape here (matches how AssessmentType.name is
        # stored -- see app/routers/assessment_types.py). Whether this
        # value actually exists for the requesting admin's organization is
        # checked later, in validate_academic_mapping(), which has
        # database + organization_id access this schema layer doesn't.
        if v is None:
            return v
        v = v.strip().upper()
        return v or None


class AIQuestionDraftOut(QuestionOutWithAnswer):
    """Same shape as any other question, plus which batch produced it --
    status is already on QuestionOutWithAnswer (inherited from QuestionOut)."""
    generation_batch_id: Optional[int] = None


class AIGenerateResponse(BaseModel):
    batch_id: int
    requested_count: int
    generated_count: int
    questions: List[AIQuestionDraftOut]
    # Human-readable reasons any raw item from the model was dropped
    # (failed validation, unknown type, etc.) -- generation still succeeds
    # with whatever passed, this is just visibility into the gap between
    # requested_count and generated_count.
    skipped: List[str] = Field(default_factory=list)


class AIBatchOut(BaseModel):
    id: int
    subject: str
    difficulty: str
    category: Optional[str] = None
    question_types: List[str] = Field(default_factory=list)
    requested_count: int
    generated_count: int
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    # Convenience counts for the batch review screen -- how many of this
    # batch's drafts are still pending vs. already approved.
    draft_count: int = 0
    approved_count: int = 0

    # ── Academic mapping (OBE) additions -- same validated request values
    # every question in this batch was stamped with (see
    # app/routers/ai_admin.py). None for batches generated before these
    # fields existed, or for a plain subject-only generation that never
    # set them.
    course_id: Optional[int] = None
    topic: Optional[str] = None
    co_code: Optional[str] = None
    k_level: Optional[str] = None
    assessment_type: Optional[str] = None

    # Set once this batch has been published as a quiz (see POST
    # /admin/ai/batches/{id}/publish) -- mirrors QuestionSet.quiz_id.
    quiz_id: Optional[int] = None

    # -- Exam Paper Builder (app/models/paper_template.py) --
    # Which uploaded model paper this batch was generated from, if any --
    # mirrors AIQuestionBatch.template_id. None for every ordinary AI
    # Question Generator/Chat batch. Lets the Exam Paper Builder page
    # list "papers generated from this template" by filtering
    # GET /admin/ai/batches client-side.
    template_id: Optional[int] = None

    class Config:
        from_attributes = True


class AIDraftUpdate(QuestionCreate):
    """Editing a draft before approval is just re-submitting corrected
    field values -- identical shape to creating any other question."""
    pass


class AIDraftCreate(QuestionCreate):
    """Manually adding an extra question into an existing (or standalone)
    draft batch -- the "+ Add" action in the review UI."""
    generation_batch_id: Optional[int] = None


class AIApproveBatchResponse(BaseModel):
    batch_id: int
    approved_count: int
    questions: List[AIQuestionDraftOut]


class AIPublishBatchRequest(BaseModel):
    """Fields needed to turn a batch's approved questions into an actual
    Quiz -- same minimal shape as Question Sets' PublishSetRequest
    (app/schemas/quiz.py). Everything else (difficulty/subject/topic)
    is taken straight from the batch itself; see
    publish_batch_as_quiz() in app/services/question_bank.py."""
    title: str
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
