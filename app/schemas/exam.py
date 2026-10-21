from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel


class ExamSubjectOut(BaseModel):
    id: int
    slug: str
    name: str
    order_index: int = 0

    class Config:
        from_attributes = True


class ExamOut(BaseModel):
    """Summary shape for the /exams catalog listing."""
    id: int
    slug: str
    # None -> shared platform catalog exam; set -> owned by that
    # organization (see app/models/exam.py). Only ever populated on the
    # /admin/exams admin-facing shapes -- the public /exams routes never
    # return an org-owned exam in the first place (see app/routers/exams.py).
    organization_id: Optional[int] = None
    name: str
    full_name: Optional[str] = None
    category: str
    is_active: bool

    class Config:
        from_attributes = True


class ExamDetailOut(ExamOut):
    """Full shape for /exams/{slug} — the landing page."""
    description: Optional[str] = None
    syllabus_text: Optional[str] = None
    exam_pattern_text: Optional[str] = None
    order_index: int = 0
    created_at: datetime
    subjects: List[ExamSubjectOut] = []

    class Config:
        from_attributes = True


# ── Admin write schemas ──────────────────────────────────────

class ExamCreate(BaseModel):
    slug: str
    name: str
    full_name: Optional[str] = None
    category: str  # "education" | "government"
    description: Optional[str] = None
    syllabus_text: Optional[str] = None
    exam_pattern_text: Optional[str] = None
    is_active: bool = True
    order_index: int = 0


class ExamUpdate(BaseModel):
    slug: Optional[str] = None
    name: Optional[str] = None
    full_name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    syllabus_text: Optional[str] = None
    exam_pattern_text: Optional[str] = None
    is_active: Optional[bool] = None
    order_index: Optional[int] = None


class ExamSubjectCreate(BaseModel):
    slug: str
    name: str
    order_index: int = 0


class ExamSubjectUpdate(BaseModel):
    slug: Optional[str] = None
    name: Optional[str] = None
    order_index: Optional[int] = None


# ── Student insights (GET /user/exams/{slug}/insights) ──────
# Shapes mirror app/services/student_insights.py's analyze() output
# exactly -- see that module's docstring for what each field means and
# how weak/strong/avoided status is decided.

class _BucketStats(BaseModel):
    total: int
    attempted: int
    correct: int
    partial: int
    wrong: int
    skipped: int
    accuracy: Optional[float] = None
    skip_rate: float
    marks_earned: float
    marks_lost_to_negative: float
    avg_seconds: Optional[float] = None


class SubjectInsightOut(_BucketStats):
    name: str
    status: str  # weak | average | strong | avoided | insufficient_data | not_covered
    share_of_questions: float


class ChapterInsightOut(_BucketStats):
    subject: str
    chapter: str
    status: str


class DifficultyInsightOut(_BucketStats):
    level: str  # easy | medium | hard | unknown


class AttemptTrendOut(BaseModel):
    attempt_id: int
    quiz_title: str
    submitted_at: Optional[str] = None
    percentage: Optional[float] = None
    correct: int
    wrong: int
    skipped: int
    accuracy: Optional[float] = None


class OverallInsightOut(_BucketStats):
    attempts: int
    questions_seen: int
    average_percentage: Optional[float] = None
    best_percentage: Optional[float] = None
    latest_percentage: Optional[float] = None
    trend_delta: Optional[float] = None


class ExamInfoOut(BaseModel):
    slug: str
    name: str


class ExamInsightsOut(BaseModel):
    """has_data=False means the student hasn't submitted any attempt for
    this exam yet -- every list is empty and `overall` is None rather
    than a div-by-zero-guarded zero row, so the frontend can show an
    empty state instead of a misleading 0% chart."""
    has_data: bool
    exam: ExamInfoOut
    overall: Optional[OverallInsightOut] = None
    subjects: List[SubjectInsightOut] = []
    chapters: List[ChapterInsightOut] = []
    weak_chapters: List[ChapterInsightOut] = []
    strong_chapters: List[ChapterInsightOut] = []
    difficulty: List[DifficultyInsightOut] = []
    attempts: List[AttemptTrendOut] = []
    uncovered_subjects: List[str] = []
    unclassified_questions: int = 0
    insights: List[str] = []


# ── Complete student analysis, all exams/quizzes (GET /user/analysis) ──
# Cross-exam counterpart of ExamInsightsOut above -- same shapes, backed by
# student_insights.load_all_records() + analyze() instead of one exam's
# load_records(). ai_summary is populated only by the separate
# POST /user/analysis/ai-summary call (see app/services/study_resources.py),
# never by the plain GET, so the fast numeric page never waits on Gemini.

class QuestionTypeInsightOut(_BucketStats):
    type: str  # multiple_choice | true_false | multiple_select | short_answer | matching


class StudentAnalysisOut(BaseModel):
    """has_data=False means the student hasn't submitted any attempt at
    all yet."""
    has_data: bool
    overall: Optional[OverallInsightOut] = None
    subjects: List[SubjectInsightOut] = []
    chapters: List[ChapterInsightOut] = []
    weak_chapters: List[ChapterInsightOut] = []
    strong_chapters: List[ChapterInsightOut] = []
    difficulty: List[DifficultyInsightOut] = []
    question_types: List[QuestionTypeInsightOut] = []
    attempts: List[AttemptTrendOut] = []
    uncovered_subjects: List[str] = []
    unclassified_questions: int = 0
    insights: List[str] = []
    ai_summary: Optional[str] = None


class AiStudySummaryOut(BaseModel):
    ai_summary: str
