"""Schemas for Student AI Practice (app/routers/student_ai.py)."""
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

DISCLAIMER = (
    "Exam likelihood is an AI estimate of how likely this kind of question is to appear in the exam, "
    "not a guarantee. Answer confidence comes from an automated double-check. "
    "If a question looks wrong, use Report."
)


class StudentAIGenerateRequest(BaseModel):
    subject: str
    difficulty: Literal["easy", "medium", "hard"]
    # One chapter from the catalog (GET /student/ai/options). Leave empty to
    # cover the whole subject.
    chapter: Optional[str] = None
    custom_topic: Optional[str] = Field(default=None, max_length=200)
    # Exam the questions are written for (NEET-UG, JEE Main, TNPSC...). Only
    # NEET-UG has a built-in syllabus; any other exam needs a custom topic.
    exam: str = Field(default="NEET-UG", min_length=2, max_length=60)
    count: int = Field(default=5, ge=1, le=10)
    # Aim the questions at the chapters this student is weakest in (from
    # their quiz history + earlier AI practice). Ignored if `chapter` is set.
    focus_weak_areas: bool = False
    # True (default): a question the AI has already written for this student
    # -- verbatim or reworded -- is skipped, and counted against the original
    # (see StudentAIQuestionOut.repeat_count). False: repeats are kept, tagged
    # as a repeat of the earlier question.
    avoid_repeats: bool = True

    @field_validator("subject")
    @classmethod
    def _subject_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Subject is required")
        return v

    @field_validator("chapter")
    @classmethod
    def _chapter_blank_to_none(cls, v: Optional[str]) -> Optional[str]:
        return (v or "").strip() or None


class StudentAIQuestionOut(BaseModel):
    """correct_option / explanation stay None until the student has answered
    (or asked to reveal) -- the answer is never sent with a fresh question."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    subject: str
    chapter: str
    difficulty: str
    text: str
    options: List[str]

    exam_likelihood: int          # 0-100
    likelihood_label: str         # High | Medium | Low
    likelihood_basis: str         # model_only | model+pyq_history
    answer_confidence: int        # 0-100
    syllabus_status: str          # in_syllabus | beyond_syllabus
    verified: bool
    reported: bool = False

    # How many times the AI wrote this same / near-identical question again
    # for this student (skipped or kept). 0 = never repeated.
    repeat_count: int = 0
    # Set when THIS question is itself a kept repeat: the earlier question's id.
    repeat_of_id: Optional[int] = None
    attempted: bool = False               # answered with a real option
    revealed: bool = False                # answered or given up -> answer visible
    last_correct: Optional[bool] = None
    correct_option: Optional[int] = None
    explanation: Optional[str] = None
    created_at: datetime


class QuotaOut(BaseModel):
    daily_limit: int
    used: int
    remaining: int


class StudentAIGenerateResponse(BaseModel):
    batch_id: int
    requested_count: int
    generated_count: int
    dropped_count: int
    questions: List[StudentAIQuestionOut]
    quota: QuotaOut
    # Human-readable notes, e.g. "No weak chapters found yet, covered the whole subject".
    notes: List[str] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER


class StudentAIAnswerRequest(BaseModel):
    # None = "show me the answer" (not counted as an attempt).
    selected_option: Optional[int] = Field(default=None, ge=0, le=3)
    seconds: Optional[float] = Field(default=None, ge=0, le=3600)


class StudentAIAnswerResult(BaseModel):
    question_id: int
    selected_option: Optional[int]
    is_correct: bool
    correct_option: int
    explanation: Optional[str]
    exam_likelihood: int
    answer_confidence: int
    attempt_number: int


class StudentAIQuizItem(BaseModel):
    question_id: int
    # None = left unanswered.
    selected_option: Optional[int] = Field(default=None, ge=0, le=3)
    seconds: Optional[float] = Field(default=None, ge=0, le=3600)


class StudentAIQuizSessionCreate(BaseModel):
    """Sent once when a timed self-quiz is submitted. Correctness and score are
    worked out on the server from the stored answer keys, never trusted from
    the client."""
    items: List[StudentAIQuizItem] = Field(min_length=1, max_length=100)
    time_limit_seconds: int = Field(ge=1, le=86400)
    time_used_seconds: float = Field(ge=0, le=86400)
    negative_marking: bool = True


class StudentAIQuizSessionOut(BaseModel):
    id: int
    created_at: datetime
    question_count: int
    correct_count: int
    wrong_count: int
    skipped_count: int
    negative_marking: bool
    score: float
    max_score: float
    accuracy: Optional[float] = None          # % of attempted questions answered correctly
    time_limit_seconds: int
    time_used_seconds: float
    avg_seconds_per_question: Optional[float] = None


class StudentAIQuizReviewItem(BaseModel):
    question_id: int
    subject: str
    chapter: str
    difficulty: str
    text: str
    options: List[str]
    selected_option: Optional[int] = None     # None = left unanswered
    correct_option: int
    is_correct: bool
    explanation: Optional[str] = None
    seconds: Optional[float] = None


class StudentAIQuizSessionDetail(StudentAIQuizSessionOut):
    """A past quiz with every question, the student's answer, the key and the
    time spent. Questions the student later removed from their practice set
    are left out and counted in removed_count."""
    items: List[StudentAIQuizReviewItem] = Field(default_factory=list)
    removed_count: int = 0
