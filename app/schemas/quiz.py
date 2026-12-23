from pydantic import BaseModel, Field, EmailStr, field_validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from app.models.quiz import DifficultyLevel, QuizType, QuizStatus
from app.schemas.user import UserOut

class QuestionCreate(BaseModel):
    text: str
    question_type: str = "multiple_choice"

    # multiple_choice / true_false
    options: List[str] = Field(default_factory=list)
    correct_option: Optional[int] = None

    # multiple_select
    correct_options: List[int] = Field(default_factory=list)
    partial_scoring: bool = False

    # short_answer
    expected_answers: List[str] = Field(default_factory=list)
    case_sensitive: bool = False

    # matching — {"left": [...], "right": [...], "correct_mapping": {"0": 2, ...}}
    matching_data: Dict[str, Any] = Field(default_factory=dict)

    explanation: Optional[str] = None
    points: float = 1
    tags: List[str] = Field(default_factory=list)
    correct_feedback: Optional[str] = None
    incorrect_feedback: Optional[str] = None

    # Question Management module additions
    category: Optional[str] = None
    difficulty: Optional[str] = None
    is_active: bool = True

    # Question Customization module additions
    negative_marks: float = 0
    order_index: int = 0
    time_limit_seconds: Optional[int] = None


class QuestionOut(BaseModel):
    id: int
    owner_id: Optional[int] = None
    # "Home" quiz -- informational only. None for questions created
    # directly in the bank, or once their home quiz has been deleted while
    # the question stayed linked elsewhere. See QuizQuestion in
    # app/models/quiz.py for what actually determines quiz membership.
    quiz_id: Optional[int] = None
    text: str
    question_type: str = "multiple_choice"
    options: List[str] = Field(default_factory=list)
    correct_options: List[int] = Field(default_factory=list)
    partial_scoring: bool = False
    expected_answers: List[str] = Field(default_factory=list)
    case_sensitive: bool = False
    matching_data: Dict[str, Any] = Field(default_factory=dict)
    explanation: Optional[str]
    points: float = 1
    tags: List[str] = Field(default_factory=list)
    correct_feedback: Optional[str] = None
    incorrect_feedback: Optional[str] = None
    category: Optional[str] = None
    difficulty: Optional[str] = None
    is_active: bool = True
    negative_marks: float = 0
    order_index: int = 0
    time_limit_seconds: Optional[int] = None
    # Read-only — populated by the dedicated image upload/remove endpoints
    # (see app/routers/admin.py), never accepted on QuestionCreate.
    image_url: Optional[str] = None
    option_images: List[Optional[str]] = Field(default_factory=list)
    # Read-only -- "draft" while awaiting AI-generation review, "approved"
    # otherwise (see app/routers/ai_admin.py). Every question created
    # through the manual/CSV paths is already "approved".
    status: str = "approved"
    generation_batch_id: Optional[int] = None

    # ── Academic mapping (OBE) additions -- see app/models/quiz.py Question
    # for the same fields' column comments. Purely descriptive/reporting;
    # None for every question created before this existed (including via
    # the manual/CSV paths, which never set these).
    topic: Optional[str] = None
    co_code: Optional[str] = None
    k_level: Optional[str] = None
    assessment_type: Optional[str] = None

    class Config:
        from_attributes = True


class QuestionOutWithAnswer(QuestionOut):
    correct_option: Optional[int] = None


class QuizCreate(BaseModel):
    title: str
    description: Optional[str] = None
    difficulty: DifficultyLevel
    subject: str
    topic: str
    quiz_type: QuizType = QuizType.scheduled
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
    instructions: Optional[str] = None
    # Admin-editable notes appended to the Test Instructions screen's
    # "Before you begin" checklist, alongside the automatic bullets derived
    # from the quiz's own settings (timer, bookmarking, etc.). One string
    # per bullet, in the order they should display.
    before_you_begin_notes: List[str] = Field(default_factory=list)
    duration_minutes: Optional[int] = None
    # Quizzes are visible/accessible to students the moment they're
    # created ("ready") — there's no separate admin-facing "publish" step
    # in the UI, so defaulting this to "draft" silently hid every quiz
    # (group-assigned or not) from every student forever, since
    # effective_quiz_status() in quiz_lifecycle.py treats "draft" as
    # permanently blocked regardless of scheduled_start/scheduled_end or
    # group assignments. See QuizFormModal's Status selector in
    # AdminQuizzes.jsx for the one legitimate way to still create a draft.
    status: QuizStatus = QuizStatus.ready
    # Explicit visibility scope: "all" (every signed-in student) or
    # "group" (only members of whichever group(s) get assigned via
    # POST /admin/quizzes/{id}/assignments — see AssignedGroups panel in
    # the frontend). Deliberately explicit rather than inferred from
    # assignment rows — see the comment on Quiz.audience in
    # app/models/quiz.py for why.
    audience: str = "all"
    passing_percentage: float = 0
    max_attempts: int = 1
    allow_retakes: bool = False
    randomize_questions: bool = False
    randomize_answers: bool = False
    random_question_count: Optional[int] = None
    random_question_categories: List[str] = Field(default_factory=list)
    show_results: bool = True
    show_answers: bool = False
    send_result_email: bool = False
    instant_feedback: bool = False
    allow_navigation: bool = True
    allow_bookmarking: bool = True
    allow_question_review: bool = True
    security_settings: Dict[str, Any] = Field(default_factory=dict)
    cover_image_url: Optional[str] = None
    timezone: str = "Asia/Kolkata"
    scoring_mode: str = "fixed"
    time_bonus: float = 0
    time_penalty: float = 0
    show_explanations: bool = False
    show_leaderboard: bool = False
    participant_limit: Optional[int] = Field(default=None, ge=1)
    join_policy: str = "open"

    # Public exam-catalog tagging (see app/models/exam.py). All optional --
    # omit entirely for an ordinary org-scoped quiz.
    exam_id: Optional[int] = None
    exam_subject_id: Optional[int] = None
    paper_type: Optional[str] = None  # "full_mock" | "subject_wise" | "previous_year" | "predicted" | "ai_generated"
    year: Optional[int] = None


class QuizUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    difficulty: Optional[DifficultyLevel] = None
    subject: Optional[str] = None
    topic: Optional[str] = None
    quiz_type: Optional[QuizType] = None
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
    is_active: Optional[bool] = None
    instructions: Optional[str] = None
    duration_minutes: Optional[int] = None
    status: Optional[QuizStatus] = None
    audience: Optional[str] = None
    before_you_begin_notes: Optional[List[str]] = None
    passing_percentage: Optional[float] = None
    max_attempts: Optional[int] = None
    allow_retakes: Optional[bool] = None
    randomize_questions: Optional[bool] = None
    randomize_answers: Optional[bool] = None
    random_question_count: Optional[int] = None
    random_question_categories: Optional[List[str]] = None
    show_results: Optional[bool] = None
    show_answers: Optional[bool] = None
    send_result_email: Optional[bool] = None
    instant_feedback: Optional[bool] = None
    allow_navigation: Optional[bool] = None
    allow_bookmarking: Optional[bool] = None
    allow_question_review: Optional[bool] = None
    security_settings: Optional[Dict[str, Any]] = None
    cover_image_url: Optional[str] = None
    timezone: Optional[str] = None
    scoring_mode: Optional[str] = None
    time_bonus: Optional[float] = None
    time_penalty: Optional[float] = None
    show_explanations: Optional[bool] = None
    show_leaderboard: Optional[bool] = None
    participant_limit: Optional[int] = Field(default=None, ge=1)
    join_policy: Optional[str] = None

    # Public exam-catalog tagging (see app/models/exam.py).
    exam_id: Optional[int] = None
    exam_subject_id: Optional[int] = None
    paper_type: Optional[str] = None
    year: Optional[int] = None


class QuizOut(BaseModel):
    id: int
    owner_id: Optional[int] = None
    title: str
    description: Optional[str]
    difficulty: DifficultyLevel
    subject: str
    topic: str
    quiz_type: QuizType
    scheduled_start: Optional[datetime]
    scheduled_end: Optional[datetime]
    is_active: bool
    created_at: datetime
    question_count: int = 0
    instructions: Optional[str] = None
    before_you_begin_notes: List[str] = Field(default_factory=list)
    duration_minutes: Optional[int] = None
    status: str = "draft"
    audience: str = "all"
    passing_percentage: float = 0
    max_attempts: int = 1
    allow_retakes: bool = False
    randomize_questions: bool = False
    randomize_answers: bool = False
    random_question_count: Optional[int] = None
    random_question_categories: List[str] = Field(default_factory=list)
    show_results: bool = True
    show_answers: bool = False
    send_result_email: bool = False
    instant_feedback: bool = False
    allow_navigation: bool = True
    allow_bookmarking: bool = True
    allow_question_review: bool = True
    security_settings: Dict[str, Any] = {}
    cover_image_url: Optional[str] = None
    timezone: str = "Asia/Kolkata"
    scoring_mode: str = "fixed"
    time_bonus: float = 0
    time_penalty: float = 0
    show_explanations: bool = False
    show_leaderboard: bool = False
    participant_limit: Optional[int] = None
    join_policy: str = "open"
    is_public: bool = False
    public_slug: Optional[str] = None
    # Fully-resolved proctoring config (easy/strict preset or manual
    # overrides) — see app/services/proctoring_config.py. Always present
    # and always fully populated so the frontend never needs its own
    # fallback/default logic for any individual setting.
    proctoring: Dict[str, Any] = Field(default_factory=dict)
    # Fully-resolved device-availability config ({"desktop": bool,
    # "tablet": bool, "mobile": bool}) -- see
    # app/services/device_config.py. Always present and fully populated,
    # same contract as `proctoring` above -- defaults to every device
    # allowed for any quiz that never set allowed_devices.
    device_restriction: Dict[str, bool] = Field(default_factory=dict)

    # Public exam-catalog tagging (see app/models/exam.py). None for every
    # ordinary org-scoped quiz.
    exam_id: Optional[int] = None
    exam_subject_id: Optional[int] = None
    paper_type: Optional[str] = None
    year: Optional[int] = None
    # Slug of the tagged exam (e.g. "neet"), resolved from exam_id -- see
    # app/models/exam.py. None for every ordinary quiz not tagged to a
    # public-catalog exam. Populated explicitly wherever this is listed
    # (see GET /user/quizzes in app/routers/user.py); not a DB column on
    # Quiz itself, so it never comes for free from from_attributes.
    exam_slug: Optional[str] = None

    class Config:
        from_attributes = True


class AdminQuizDetail(QuizOut):
    questions: List[QuestionOutWithAnswer] = Field(default_factory=list)

class QuizDetail(QuizOut):
    questions: List[QuestionOut] = Field(default_factory=list)


class PublicLinkOut(BaseModel):
    is_public: bool
    public_slug: Optional[str] = None


class BulkPublicLinkRequest(BaseModel):
    # Explicit ids the admin selected in the UI. If empty/omitted,
    # POST /admin/quizzes/bulk-public-link falls back to every
    # audience == 'public_catalog' quiz the caller can see (see the
    # route's own docstring in app/routers/admin.py) -- the "generate
    # links for the whole exam catalog in one go" path.
    quiz_ids: List[int] = Field(default_factory=list)


class BulkPublicLinkResultItem(BaseModel):
    quiz_id: int
    title: str
    is_public: bool = False
    public_slug: Optional[str] = None
    error: Optional[str] = None


class BulkPublicLinkResponse(BaseModel):
    results: List[BulkPublicLinkResultItem]
    succeeded: int
    failed: int


class BulkDeleteQuestionsRequest(BaseModel):
    question_ids: List[int]


class BulkDeleteQuestionsResponse(BaseModel):
    deleted: int
    not_found: List[int] = Field(default_factory=list)


class QuestionReorderRequest(BaseModel):
    # The full, reordered list of this quiz's question ids — must contain
    # exactly the quiz's existing question ids (see PUT
    # /admin/quizzes/{id}/questions/reorder).
    question_ids: List[int]


class AttemptStartRequest(BaseModel):
    """Optional body for POST /user/quizzes/{id}/start. Only meaningful the
    first time an attempt is created for a quiz -- resuming an existing
    in-progress attempt ignores it, since the mode was already locked in
    when that attempt started. See QuizAttempt.scoring_mode.
    """
    scoring_mode: Optional[str] = None

    @field_validator("scoring_mode")
    @classmethod
    def _validate_scoring_mode(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip().lower()
        if v not in ("negative", "no_negative"):
            raise ValueError("scoring_mode must be 'negative' or 'no_negative'")
        return v


class PublicStartRequest(BaseModel):
    name: str
    email: EmailStr


class SubmitAnswers(BaseModel):
    # int for multiple_choice/true_false, List[int] for multiple_select,
    # str for short_answer/essay, Dict[str,int] for matching.
    answers: Dict[int, Any]
    # Same shape/merge behaviour as AttemptProgressUpdate.question_times —
    # the final flush of per-question timing at submit time.
    question_times: Dict[int, float] = Field(default_factory=dict)


class AttemptProgressUpdate(BaseModel):
    answers: Dict[int, Any] = Field(default_factory=dict)
    bookmarks: List[int] = Field(default_factory=list)
    # Seconds spent on each question so far, keyed by question id -- merged
    # into QuizAttempt.question_times rather than replacing it outright, so
    # a partial snapshot (e.g. only the questions visited since the last
    # save) never erases timing already recorded for other questions.
    question_times: Dict[int, float] = Field(default_factory=dict)


class AttemptActivityCreate(BaseModel):
    event_type: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AttemptActivityOut(BaseModel):
    id: int
    attempt_id: int
    event_type: str
    metadata: Dict[str, Any]
    created_at: datetime
    # Same per-occurrence risk-score weight as ProctoringEventOut.risk_weight
    # (see app/services/risk_score.py:weight_for), for the subset of
    # activity event_types that also happen to be scored proctoring signals
    # (tab_switched, window_blurred, etc.). 0 for purely informational
    # activity types (e.g. question navigation) that were never part of the
    # scored signal set -- not every row here has a "priority".
    risk_weight: float = 0

    class Config:
        from_attributes = True


class AttemptOut(BaseModel):
    id: int
    quiz_id: int
    # Proctoring summary for admin lists (None when the quiz is not proctored).
    risk_level: Optional[str] = None
    risk_score: Optional[float] = None
    user_id: Optional[int] = None
    score: int
    total: int
    submitted: bool
    started_at: datetime
    submitted_at: Optional[datetime]
    quiz_title: Optional[str] = None
    difficulty: Optional[str] = None
    user: Optional[UserOut] = None
    guest_name: Optional[str] = None
    guest_email: Optional[str] = None
    status: str = "in_progress"
    max_points: float = 0
    obtained_points: float = 0
    percentage: float = 0
    total_points: float = 0
    time_spent_seconds: int = 0
    attempt_number: int = 1
    passed: Optional[bool] = None
    auto_submitted: bool = False
    correct_answers: int = 0
    incorrect_answers: int = 0
    partial_answers: int = 0
    unanswered_questions: int = 0
    question_order: List[int] = Field(default_factory=list)
    bookmarks: List[int] = Field(default_factory=list)
    # Seconds spent per question, keyed by question id (string, since JSON
    # always serialises dict keys as strings) -- see QuizAttempt.question_times.
    question_times: Dict[str, float] = Field(default_factory=dict)
    # The scoring mode actually used for this attempt -- "negative" (every
    # question graded with its own negative_marks, the original behaviour)
    # or "no_negative" (practice mode, negative marking suppressed for this
    # attempt). None for every attempt started before this existed, and for
    # any quiz that never offers the choice -- treat None the same as
    # "negative". See QuizAttempt.scoring_mode.
    scoring_mode: Optional[str] = None
    # Entrance-exam-style percentile among this quiz's finalized attempts
    # ("scored better than N% of test-takers") -- see
    # app/services/percentile.py. None until the attempt is finalized, or
    # if the quiz has show_results off.
    percentile: Optional[float] = None
    # The quiz's own "Show Results" setting -- lets the frontend decide,
    # right after submit, whether to offer a "View Results" link at all
    # (see the post-submit Acknowledgement page) rather than sending the
    # student into a Result page that would just show nothing useful.
    show_results: bool = True

    class Config:
        from_attributes = True


class AttemptResult(AttemptOut):
    answers: Dict[str, Any]   # JSON always serialises dict keys as strings
    questions: List[QuestionOutWithAnswer] = Field(default_factory=list)
    essay_pending: int = 0
    # Teacher-reviewed marks for essay / coding answers: {question_id: {points, feedback}}
    written_grades: Dict[str, Any] = Field(default_factory=dict)
    # Per-question "correct"/"partial"/"wrong"/"skipped"/"pending" status
    # for THIS attempt's own answers -- computed server-side from the real
    # (never-stripped) question data, so it stays accurate even when
    # quiz.show_answers hides the correct answers themselves. See
    # compute_answer_status() in app/services/question_types.py.
    answer_status: Dict[str, str] = Field(default_factory=dict)
    # The quiz's own "Show Correct Answers" setting, so the frontend knows
    # whether it's safe to reveal a "correct"/"wrong"/"partial" verdict for
    # a question at all. When this is False, only the "skipped"/"pending"
    # values in answer_status should ever be shown to the student -- never
    # "correct"/"wrong"/"partial", even though answer_status still computes
    # them internally for scoring purposes.
    show_answers: bool = True


class PublicAttemptOut(AttemptOut):
    attempt_token: str


class AttemptStartOut(AttemptOut):
    questions: List[QuestionOut] = Field(default_factory=list)
    # Only set for guest (public-link) attempts — see app/routers/public.py.
    # The authenticated /user/quizzes/{id}/start path never passes this;
    # auth there is the student's own JWT, not a per-attempt token.
    attempt_token: Optional[str] = None


# ── Test Instructions (pre-start summary) ───────────────────────────────────

class TestInstructionsOut(BaseModel):
    """Everything the Dashboard → Available Tests → Test Instructions screen
    needs, without creating an attempt or exposing answer keys."""
    id: int
    title: str
    description: Optional[str] = None
    instructions: Optional[str] = None
    before_you_begin_notes: List[str] = Field(default_factory=list)
    subject: str
    topic: str
    difficulty: DifficultyLevel
    question_count: int = 0
    duration_minutes: Optional[int] = None
    passing_percentage: float = 0
    max_attempts: int = 1
    allow_retakes: bool = False
    attempts_used: int = 0
    attempts_remaining: int = 0
    allow_bookmarking: bool = True
    allow_navigation: bool = True
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
    can_start: bool = True
    block_reason: Optional[str] = None
    has_in_progress_attempt: bool = False
    in_progress_attempt_id: Optional[int] = None
    # Slug of the exam this quiz is tagged to (e.g. "neet"), if any -- see
    # app/models/exam.py. None for every ordinary quiz not tagged to a
    # public-catalog exam. Lets the Test Instructions screen offer an
    # exam-specific pre-start choice (currently: NEET's negative-marking
    # toggle for self-registered students) without hardcoding quiz ids.
    exam_slug: Optional[str] = None
    # The scoring mode this quiz's IN-PROGRESS attempt (if any) was
    # already started with -- lets the frontend skip re-asking the
    # negative-marking question on Resume, since it's locked in already.
    in_progress_scoring_mode: Optional[str] = None


# ── Manual grading (essay / free-response questions) ────────────────────────

class QuestionGradeIn(BaseModel):
    question_id: int
    points: float
    feedback: Optional[str] = None


class AttemptGradeRequest(BaseModel):
    grades: List[QuestionGradeIn]


# ── AI-assisted grading (Grading Queue "AI Grade" button) ──────────────────
# Purely advisory -- see app/services/ai_grading.py and the
# POST /admin/attempts/{id}/grade/ai route in app/routers/admin.py. Returns
# a suggested points + reasoning per essay question; the admin still
# reviews/edits and saves through the AttemptGradeRequest route above,
# exactly like a fully-manual grade.

class AIGradeRequest(BaseModel):
    # How lenient the AI should be when scoring free-text answers.
    leniency: str = "strict"

    @field_validator("leniency")
    @classmethod
    def _validate_leniency(cls, v: str) -> str:
        v = (v or "").strip().lower()
        allowed = {"liberal", "strict", "hard"}
        if v not in allowed:
            raise ValueError(f"Unknown leniency '{v}' -- expected one of {', '.join(sorted(allowed))}")
        return v


class AIGradeSuggestionOut(BaseModel):
    question_id: int
    points: float
    reasoning: str


class AIGradeResponseOut(BaseModel):
    items: List[AIGradeSuggestionOut] = Field(default_factory=list)


class GradableAnswerOut(BaseModel):
    question_id: int
    text: str
    question_type: str
    points: float
    student_answer: Optional[Any] = None
    correct_answer: Optional[Any] = None
    is_auto_graded: bool = False
    given_answer: Optional[str] = None
    current_points: Optional[float] = None
    current_feedback: Optional[str] = None
    grade_source: Optional[str] = None   # "ai" or "teacher"
    model_answer: Optional[str] = None   # reference answer for written questions
    # How long the student spent on this question, if recorded — see
    # QuizAttempt.question_times. None for older attempts taken before this
    # was tracked.
    time_seconds: Optional[float] = None


class AttemptGradingOut(BaseModel):
    attempt_id: int
    quiz_title: str
    student: Optional[str] = None
    status: str
    items: List[GradableAnswerOut] = Field(default_factory=list)


class AnalyticsTestSummary(BaseModel):
    attempts: int = 0
    average_score: float = 0
    highest_score: float = 0
    lowest_score: float = 0
    pass_percentage: float = 0
    failure_percentage: float = 0
    average_completion_time: float = 0


class AnalyticsQuestionOut(BaseModel):
    question_id: int
    text: str
    question_type: str
    category: Optional[str] = None
    attempts: int = 0
    correct_percentage: float = 0
    incorrect_percentage: float = 0
    partial_percentage: float = 0
    unanswered_percentage: float = 0
    # Average seconds spent on this question, across every attempt that
    # recorded a time for it (see QuizAttempt.question_times). 0 when no
    # attempt has timing data for this question yet.
    average_time_seconds: float = 0


class AnalyticsCategoryOut(BaseModel):
    category: str
    questions: int = 0
    average_score: float = 0
    correct_percentage: float = 0


# ── Quiz leaderboard (percentile ranking) ───────────────────────────────────

class LeaderboardEntryOut(BaseModel):
    rank: int
    attempt_id: int
    user_id: Optional[int] = None
    student_name: Optional[str] = None
    guest_name: Optional[str] = None
    percentage: float = 0
    obtained_points: float = 0
    max_points: float = 0
    percentile: float = 0
    passed: Optional[bool] = None
    submitted_at: Optional[datetime] = None


class LeaderboardOut(BaseModel):
    quiz_id: int
    quiz_title: str
    total_participants: int = 0
    entries: List[LeaderboardEntryOut] = Field(default_factory=list)


class QuizAnalyticsOut(BaseModel):
    quiz_id: int
    quiz_title: str
    test_summary: AnalyticsTestSummary
    question_analytics: List[AnalyticsQuestionOut] = Field(default_factory=list)
    category_analytics: List[AnalyticsCategoryOut] = Field(default_factory=list)
    difficult_questions: List[AnalyticsQuestionOut] = Field(default_factory=list)


class GroupMemberOut(BaseModel):
    student_id: int
    username: str
    name: Optional[str] = None
    email: Optional[str] = None


class GroupCreate(BaseModel):
    name: str
    description: Optional[str] = None
    # Open group: any signed-in user can find and join it themselves.
    is_open: bool = False


class GroupUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_open: Optional[bool] = None


class GroupOut(BaseModel):
    id: int
    owner_id: int
    name: str
    description: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    member_count: int = 0
    members: List[GroupMemberOut] = Field(default_factory=list)
    # Name of the group's owner (admin/manager) -- populated on the
    # student-facing GET /user/groups listing (see app/routers/user.py)
    # so a student can see who runs each group they're in. Left unset
    # (None) on the admin-facing serialization, which doesn't need it.
    owner_name: Optional[str] = None
    # Invite state, so the groups list can reflect an already-created
    # invite without a separate call. The token itself is safe here since
    # this endpoint is already scoped to the group's own owner.
    invite_token: Optional[str] = None
    invitation_enabled: bool = True
    invitation_max_uses: Optional[int] = None
    invitation_use_count: int = 0
    is_open: bool = False
    # Whether the group's chat is switched on (see Group.chat_enabled and
    # app/routers/group_chat.py).
    chat_enabled: bool = False

    class Config:
        from_attributes = True


class OpenGroupOut(BaseModel):
    """An open (self-join) group as shown to ANY signed-in user on the
    student Groups page -- deliberately without the member roster, invite
    token, or owner id, since the viewer isn't a member yet."""
    id: int
    name: str
    description: Optional[str] = None
    owner_name: Optional[str] = None
    organization_name: Optional[str] = None
    member_count: int = 0
    is_member: bool = False
    created_at: datetime


class GroupMemberAddRequest(BaseModel):
    student_id: int


class GroupInviteOut(BaseModel):
    group_id: int
    group_name: str
    description: Optional[str] = None
    owner_name: Optional[str] = None
    invite_token: str
    member_count: int = 0
    invitation_enabled: bool = True
    invitation_expires_at: Optional[datetime] = None
    invitation_max_uses: Optional[int] = None
    invitation_use_count: int = 0
    # None when invitation_max_uses is None (unlimited), else the number
    # of joins still permitted before the link stops working.
    uses_remaining: Optional[int] = None


class GroupInviteCreateRequest(BaseModel):
    # None (the default) means unlimited uses, matching today's behaviour.
    max_uses: Optional[int] = Field(default=None, ge=1)


class GroupInviteAction(BaseModel):
    action: str


class GroupInviteJoinRequest(BaseModel):
    invite_token: str


class TestAssignmentCreate(BaseModel):
    quiz_id: int
    student_id: Optional[int] = None
    group_id: Optional[int] = None
    due_at: Optional[datetime] = None
    available_from: Optional[datetime] = None
    available_until: Optional[datetime] = None
    max_attempts: Optional[int] = Field(default=None, ge=1)
    time_limit_minutes: Optional[int] = Field(default=None, ge=1)
    is_active: bool = True


class TestAssignmentOut(BaseModel):
    id: int
    owner_id: int
    quiz_id: int
    quiz_title: str
    student_id: Optional[int] = None
    student_name: Optional[str] = None
    group_id: Optional[int] = None
    group_name: Optional[str] = None
    assigned_at: datetime
    due_at: Optional[datetime] = None
    status: str = "assigned"
    available_from: Optional[datetime] = None
    available_until: Optional[datetime] = None
    max_attempts: Optional[int] = None
    time_limit_minutes: Optional[int] = None
    is_active: bool = True


class TestAssignmentProgressOut(BaseModel):
    assignment_id: int
    quiz_id: int
    quiz_title: str
    status: str
    student_id: Optional[int] = None
    student_name: Optional[str] = None
    group_name: Optional[str] = None
    due_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    attempt_id: Optional[int] = None


# ── Manual/batch result email (admin Results page) ───────────────────────

class SendResultEmailRequest(BaseModel):
    attempt_ids: List[int]
    subject: str
    # Plain-text body. May contain {{name}}, {{quiz}}, {{score}},
    # {{max_points}}, {{percentage}}, {{passing_percentage}}, {{status}}
    # placeholders — substituted per-attempt at send time (see
    # app/routers/admin.py:send_result_email_batch) so one edited
    # template can be reused across every selected student/guest.
    body: str


class SendResultEmailResultItem(BaseModel):
    attempt_id: int
    email: Optional[str] = None
    sent: bool
    error: Optional[str] = None


class SendResultEmailResponse(BaseModel):
    results: List[SendResultEmailResultItem]


# ── Send test link to selected students (admin Test Editor / Quizzes) ──────
# Lets an admin pick specific students and email them a direct link to take
# a quiz right now, independent of the automatic "quiz became available"
# notification (_notify_quiz_available) and the automatic 1-hour-before
# reminder (_reminder_dispatcher in app/main.py) -- both of those follow
# the quiz's audience/assignment rules, this is an explicit, arbitrary pick.

class SendQuizLinkRequest(BaseModel):
    user_ids: List[int]


class SendQuizLinkResultItem(BaseModel):
    user_id: int
    email: Optional[str] = None
    sent: bool
    error: Optional[str] = None


class SendQuizLinkResponse(BaseModel):
    results: List[SendQuizLinkResultItem]


# ── Guest → account conversion (admin Results page) ────────────────────────
# A public-link attempt only ever collects a name + email (see
# PublicStartRequest) and has no login. This lets an admin turn selected
# guest attempts into real accounts in one action: username = email,
# a random password is generated, the attempt is linked to the new
# account, and the credentials are emailed to the guest. If an account
# with that email already exists, the attempt is linked to it instead
# of minting a second account / password.

class CreateGuestAccountsRequest(BaseModel):
    attempt_ids: List[int]


class CreateGuestAccountsResultItem(BaseModel):
    attempt_id: int
    email: Optional[str] = None
    username: Optional[str] = None
    created: bool = False        # a brand-new account was created
    linked: bool = False         # attempt was linked to an account (new or existing)
    email_sent: bool = False
    error: Optional[str] = None


class CreateGuestAccountsResponse(BaseModel):
    results: List[CreateGuestAccountsResultItem]


# ── Question Set generation (Question Bank → non-overlapping exam sets) ────
# Draws N sets out of a bank (Question.category) using per-unit/per-
# difficulty rules (Question.tags / Question.difficulty), guaranteeing via
# QuestionSetItem.question_id's DB-level uniqueness that no question is ever
# reused across sets. See generate_sets() in app/services/question_bank.py.

class QuestionSetRule(BaseModel):
    unit_tag: str          # matches an entry in Question.tags, e.g. "unit1"
    difficulty: str        # matches Question.difficulty, e.g. "easy"
    count: int = Field(gt=0)


class GenerateSetsRequest(BaseModel):
    bank_category: str                     # matches Question.category, e.g. "Common Exam Bank"
    rules: List[QuestionSetRule]
    num_sets: int = Field(gt=0, le=50)


class QuestionSetItemOut(BaseModel):
    question_id: int
    unit_tag: str
    difficulty: str

    class Config:
        from_attributes = True


class QuestionSetOut(BaseModel):
    id: int
    batch_id: str
    bank_category: str
    set_number: int
    rules_snapshot: List[Dict[str, Any]]
    quiz_id: Optional[int] = None
    created_at: datetime
    items: List[QuestionSetItemOut] = Field(default_factory=list)

    class Config:
        from_attributes = True


class GenerateSetsResponse(BaseModel):
    batch_id: str
    sets: List[QuestionSetOut]


class PublishSetRequest(BaseModel):
    # Fields needed to turn a QuestionSet into an actual Quiz — mirrors the
    # minimal subset of QuizCreate the publish flow actually needs from the
    # admin (title/schedule); everything else (difficulty, subject, topic,
    # audience, etc.) takes sane defaults and can be edited on the quiz
    # afterwards like any other quiz.
    title: str
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
