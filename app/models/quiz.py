from datetime import datetime
from zoneinfo import ZoneInfo
import enum

from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Enum as SAEnum,
    Text,
    JSON,
    Numeric,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship

from app.database import Base
from app.services.proctoring_config import resolve_proctoring_config
from app.services.device_config import resolve_device_restriction


# Indian Standard Time
IST = ZoneInfo("Asia/Kolkata")


def now_ist():
    # Return IST without timezone info
    return datetime.now(IST).replace(tzinfo=None)


class DifficultyLevel(str, enum.Enum):
    easy = "easy"
    medium = "medium"
    hard = "hard"


class QuizType(str, enum.Enum):
    scheduled = "scheduled"  # self-paced, browsable/takeable by users within scheduled_start/scheduled_end
    live = "live"  # only ever run through a hosted Live Quiz channel — never shown to users directly


class QuizStatus(str, enum.Enum):
    draft = "draft"
    ready = "ready"
    scheduled = "scheduled"
    live = "live"
    ended = "ended"
    archived = "archived"


class QuestionType(str, enum.Enum):
    multiple_choice = "multiple_choice"
    true_false = "true_false"
    multiple_select = "multiple_select"
    short_answer = "short_answer"
    essay = "essay"
    coding = "coding"
    matching = "matching"


class PaperType(str, enum.Enum):
    """Content-type tag for public exam-catalog quizzes (see
    app/models/exam.py). None for every ordinary org-scoped quiz."""
    full_mock = "full_mock"
    subject_wise = "subject_wise"
    previous_year = "previous_year"
    predicted = "predicted"
    ai_generated = "ai_generated"


class Quiz(Base):
    __tablename__ = "quizzes"

    id = Column(Integer, primary_key=True, index=True)

    # The admin who created this quiz. Nullable at the DB level only so the
    # migration that introduces this column can add it to an existing table
    # without a backfill transaction failing -- every quiz created from here
    # on always gets one (see POST /admin/quizzes), and every admin-facing
    # read/write route in app/routers/admin.py filters on it so one admin
    # never sees or edits another admin's quiz. Deliberately NOT consulted
    # by student-facing access control (app/services/quiz_access.py) --
    # which student can take a quiz is governed by audience/assignments,
    # not by who authored it.
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    # Denormalized copy of the owner's organization_id at creation time --
    # lets an org-wide Admin (see app/models/user.py UserRole.ADMIN) filter
    # "every quiz in my organization" with one indexed column instead of a
    # join through users on every listing/analytics query. A Manager keeps
    # filtering on owner_id exactly as before; this column is additive and
    # not yet consulted anywhere (wiring it into the admin routers'
    # existing owner_id filters is a separate follow-up pass).
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    title = Column(String, nullable=False)
    description = Column(Text)

    difficulty = Column(SAEnum(DifficultyLevel), nullable=False)
    subject = Column(String, nullable=False)
    topic = Column(String, nullable=False)

    # Plain string (not a native Postgres enum) so existing databases can pick
    # it up with a simple ADD COLUMN — see init_db() in database.py.
    quiz_type = Column(String, nullable=False, default=QuizType.scheduled.value, server_default=QuizType.scheduled.value)

    # Explicit visibility scope, set by the admin at create/edit time —
    # "all" (every signed-in student) or "group" (only members of
    # whichever group(s) are currently assigned via TestAssignment).
    # Deliberately explicit rather than inferred from whether any
    # TestAssignment rows currently exist: inferring it meant removing the
    # last assigned group silently reopened the quiz to every student
    # instead of leaving it restricted-but-assigned-to-no-one. See
    # can_user_access_quiz()/require_quiz_access() in
    # app/services/quiz_access.py, which are the only things that read
    # this column for access control.
    audience = Column(String, nullable=False, default="all", server_default="all")

    scheduled_start = Column(DateTime, nullable=True)
    scheduled_end = Column(DateTime, nullable=True)

    is_active = Column(Boolean, default=True)

    # Additive ClassMarker-style settings. Existing rows retain safe defaults.
    instructions = Column(Text, nullable=True)
    # Admin-editable custom notes appended to the Test Instructions screen's
    # "Before you begin" checklist (see TestInstructionsOut.before_you_begin_notes
    # and TestInstructions.jsx) -- alongside the automatic, settings-derived
    # bullets (autosave, timer, bookmarking, etc.), which stay computed and
    # are never editable themselves since they must always reflect the
    # quiz's actual configuration. One string per bullet point, in order.
    before_you_begin_notes = Column(JSON, nullable=False, default=list, server_default="[]")
    duration_minutes = Column(Integer, nullable=True)
    status = Column(String, nullable=False, default="draft", server_default="draft")
    passing_percentage = Column(Float, nullable=False, default=0, server_default="0")
    max_attempts = Column(Integer, nullable=False, default=1, server_default="1")
    allow_retakes = Column(Boolean, nullable=False, default=False, server_default="false")
    randomize_questions = Column(Boolean, nullable=False, default=False, server_default="false")
    randomize_answers = Column(Boolean, nullable=False, default=False, server_default="false")
    random_question_count = Column(Integer, nullable=True)
    random_question_categories = Column(JSON, nullable=False, default=list, server_default="[]")
    show_results = Column(Boolean, nullable=False, default=True, server_default="true")
    show_answers = Column(Boolean, nullable=False, default=False, server_default="false")
    # When true, a result summary email is sent to the student's (or
    # guest's) email address as soon as their attempt is submitted/graded.
    # See app/core/email_client.py + the submit flows in
    # app/routers/user.py and app/routers/public.py.
    send_result_email = Column(Boolean, nullable=False, default=False, server_default="false")
    instant_feedback = Column(Boolean, nullable=False, default=False, server_default="false")
    allow_navigation = Column(Boolean, nullable=False, default=True, server_default="true")
    allow_bookmarking = Column(Boolean, nullable=False, default=True, server_default="true")
    allow_question_review = Column(Boolean, nullable=False, default=True, server_default="true")
    security_settings = Column(JSON, nullable=False, default=dict, server_default="{}")
    cover_image_url = Column(String, nullable=True)
    timezone = Column(String, nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")
    scoring_mode = Column(String, nullable=False, default="fixed", server_default="fixed")
    time_bonus = Column(Float, nullable=False, default=0, server_default="0")
    time_penalty = Column(Float, nullable=False, default=0, server_default="0")
    show_explanations = Column(Boolean, nullable=False, default=False, server_default="false")
    show_leaderboard = Column(Boolean, nullable=False, default=False, server_default="false")
    participant_limit = Column(Integer, nullable=True)
    join_policy = Column(String, nullable=False, default="open", server_default="open")

    # Public shareable link — anyone with the link can take the quiz
    # without an account. public_slug is only ever set once (kept even
    # after disabling) so re-enabling the link reuses the same URL.
    is_public = Column(Boolean, nullable=False, default=False, server_default="false")
    public_slug = Column(String, nullable=True, unique=True)

    # Public exam-catalog tagging (see app/models/exam.py). All nullable --
    # every existing/ordinary quiz is completely unaffected. A quiz only
    # shows up on /exams/{slug} once it's also audience == 'public_catalog'
    # and status == 'ready' (see GET /exams/{slug}/quizzes in
    # app/routers/exams.py) -- tagging alone does not publish it.
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="SET NULL"), nullable=True, index=True)
    exam_subject_id = Column(Integer, ForeignKey("exam_subjects.id", ondelete="SET NULL"), nullable=True, index=True)
    paper_type = Column(SAEnum(PaperType), nullable=True)
    # Year this paper is for/predicted for -- previous_year and predicted
    # paper_types are versioned by this.
    year = Column(Integer, nullable=True)

    # Set once the "quiz starts in ~1 hour" reminder email has gone out for
    # this quiz's scheduled_start, so the background dispatcher (see
    # _reminder_dispatcher in app/main.py) never sends it twice. Reset to
    # NULL whenever scheduled_start actually changes (see PUT
    # /admin/quizzes/{id} in app/routers/admin.py) so rescheduling a quiz
    # re-arms its reminder instead of silently staying "already sent" for
    # a start time that no longer applies.
    reminder_sent_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=now_ist)

    # NOTE: this only reflects questions whose *home* quiz_id points here
    # (see Question.quiz_id) -- it is NOT the authoritative list of a
    # quiz's questions (that's QuizQuestion / app/services/question_bank.py)
    # and must not be relied on for taking/scoring/grading/analytics.
    # No delete-orphan cascade: a question can be linked into other quizzes
    # too, so deleting this quiz must not blindly delete it -- see the
    # explicit cleanup in DELETE /admin/quizzes/{id} instead.
    questions = relationship(
        "Question",
        back_populates="quiz",
        order_by="Question.order_index, Question.id",
    )

    attempts = relationship(
        "QuizAttempt",
        back_populates="quiz",
    )

    assignments = relationship("TestAssignment", back_populates="quiz", cascade="all, delete-orphan")

    @property
    def proctoring(self) -> dict:
        """Effective, fully-resolved proctoring config for this quiz (easy /
        strict preset, or manual overrides) — see
        app/services/proctoring_config.py. A plain Python property (not a
        DB column) so it's derived fresh from security_settings every time
        rather than risking staleness; picked up automatically by any
        QuizOut response built directly from this ORM object (FastAPI's
        from_attributes reads properties same as columns) — routes that
        build QuizDetail/AdminQuizDetail field-by-field set it explicitly.
        """
        return resolve_proctoring_config(self.security_settings)

    @property
    def device_restriction(self) -> dict:
        """Effective, fully-resolved {"desktop": bool, "tablet": bool,
        "mobile": bool} device-availability config for this quiz -- see
        app/services/device_config.py. Same derive-fresh-every-time /
        auto-picked-up-by-QuizOut pattern as `proctoring` above.
        """
        return resolve_device_restriction(self.security_settings)


class Question(Base):
    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, index=True)

    # The admin who created this question -- independent of quiz_id ("home"
    # quiz) below, since a question can be created directly in the bank and
    # can be linked into multiple quizzes. Every admin-facing question
    # route filters on this so the Question Bank, per-quiz question lists,
    # and CRUD are all scoped to the current admin. Nullable for the same
    # migration-safety reason as Quiz.owner_id above.
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    # Same denormalized-org-id pattern as Quiz.organization_id above.
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    # "Home" quiz -- informational only (which quiz this question was
    # originally created for; shown in the bank UI). Nullable so a
    # question can be created directly in the bank with no quiz at all,
    # and left in place (rather than deleted) when its home quiz is
    # removed but the question is still linked elsewhere. Never used to
    # determine what a quiz actually contains -- see QuizQuestion above
    # and app/services/question_bank.py.
    quiz_id = Column(
        Integer,
        ForeignKey("quizzes.id"),
        nullable=True,
    )

    text = Column(Text, nullable=False)

    # MCQ / true-false: the option list and the single correct index.
    # Nullable because multiple_select/short_answer/essay/matching don't
    # use a single correct_option index — see the type-specific columns
    # below instead.
    options = Column(JSON, nullable=False, default=list, server_default="[]")

    correct_option = Column(Integer, nullable=True)

    explanation = Column(Text)

    question_type = Column(String, nullable=False, default=QuestionType.multiple_choice.value, server_default=QuestionType.multiple_choice.value)
    points = Column(Float, nullable=False, default=1, server_default="1")
    tags = Column(JSON, nullable=False, default=list, server_default="[]")
    expected_answers = Column(JSON, nullable=False, default=list, server_default="[]")
    case_sensitive = Column(Boolean, nullable=False, default=False, server_default="false")
    correct_feedback = Column(Text, nullable=True)
    incorrect_feedback = Column(Text, nullable=True)

    # ── Question Management module additions (additive, all optional) ──
    category = Column(String, nullable=True)
    # Per-question difficulty override; falls back to the quiz's difficulty
    # in the UI when unset. Deliberately a free string (not the quiz-level
    # DifficultyLevel enum) so it stays additive/non-breaking.
    difficulty = Column(String, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    # multiple_select: indices of every correct option (options column
    # supplies the choices themselves, same as MCQ).
    correct_options = Column(JSON, nullable=False, default=list, server_default="[]")
    # multiple_select: award partial credit for a partially-correct
    # selection instead of all-or-nothing.
    partial_scoring = Column(Boolean, nullable=False, default=False, server_default="false")

    # matching: {"left": [...], "right": [...], "correct_mapping": {"0": 2, ...}}
    # kept as a single JSON blob (rather than three columns) so the shape
    # can evolve without another migration.
    matching_data = Column(JSON, nullable=False, default=dict, server_default="{}")

    year = Column(Text)

    # ── Question Customization module additions (additive, all optional) ──
    # Points deducted from the attempt's score when this question is
    # answered incorrectly (never applied to an unanswered/skipped
    # question). Only used by the autograded types — see grade_question()
    # in app/services/question_types.py. Never negative (enforced in
    # validate_question_data).
    negative_marks = Column(Float, nullable=False, default=0, server_default="0")

    # Question-level image, plus one optional image per answer option
    # (index-aligned with the `options` column — option_images[i] is the
    # image for options[i], missing/None if that option has no image).
    # Both store a public ImageKit URL; uploads never go through this
    # JSON create/update payload — see the dedicated /admin/questions/{id}
    # /image(s) routes in app/routers/admin.py, which mirror how
    # User.profile_url is uploaded via its own endpoint rather than
    # PUT /auth/me.
    image_url = Column(String, nullable=True)
    option_images = Column(JSON, nullable=False, default=list, server_default="[]")

    # Explicit display/take order within a quiz, independent of insertion
    # (id) order — see PUT /admin/quizzes/{id}/questions/reorder. Existing
    # rows default to 0, so ORDER BY order_index, id keeps today's id-order
    # behaviour unchanged until an admin actually reorders something.
    order_index = Column(Integer, nullable=False, default=0, server_default="0")

    # Optional soft per-question countdown shown to the student while
    # taking the quiz (see TakeQuiz.jsx / PublicTakeQuiz.jsx). Unlike the
    # quiz-level duration_minutes, this is NOT backend-enforced — there is
    # no per-question attempt-timing state to check it against — it only
    # nudges the UI to auto-advance once it elapses.
    time_limit_seconds = Column(Integer, nullable=True)

    # ── Academic mapping (OBE) additions ──
    # Purely descriptive/reporting metadata tying a question back to a
    # Course's structure -- nothing here is validated or read by
    # validate_question_data()/grade_question() in
    # app/services/question_types.py, and none of it changes question_type
    # behaviour. All four are additive and nullable so every existing
    # question (including AI-generated ones) keeps working unchanged with
    # these left NULL.
    co_code = Column(String, nullable=True)          # e.g. "CO1" -- matches CourseOutcome.code, no FK yet
    k_level = Column(String, nullable=True)          # Bloom's/Knowledge level, e.g. "K2"
    topic = Column(String, nullable=True)             # free-text syllabus topic label (not FK'd to SyllabusTopic yet)
    assessment_type = Column(String, nullable=True)   # e.g. "formative", "summative"

    # ── AI Question Generation module ──
    # "draft" for AI-generated questions awaiting admin review (see
    # app/routers/ai_admin.py) -- excluded by default from the reusable
    # Question Bank listing (GET /admin/question-bank) so an unreviewed
    # question can't accidentally be added to a quiz. "approved" once an
    # admin has reviewed and confirmed it. Every question created through
    # the pre-existing manual/CSV paths defaults straight to "approved"
    # so none of today's behaviour changes.
    status = Column(String, nullable=False, default="approved", server_default="approved")

    # Which AI generation run produced this question, if any -- see
    # AIQuestionBatch below. Null for every manually/CSV-created question.
    generation_batch_id = Column(Integer, ForeignKey("ai_question_batches.id", ondelete="SET NULL"), nullable=True, index=True)

    # -- Previous-year paper ingestion (app/models/paper_source.py) --
    # Direct link back to the source paper this question was OCR'd/
    # extracted from -- set only for questions produced by
    # app/services/paper_ingestion.py (mirrors generation_batch_id, but
    # never cleared just because the batch is deleted; see
    # ExamPaperSource.questions for the reverse side). Null for every
    # manually-created, CSV-imported, or Gemini-generated question.
    paper_source_id = Column(Integer, ForeignKey("exam_paper_sources.id", ondelete="SET NULL"), nullable=True, index=True)

    # Where the *correct answer* on this question actually came from --
    # deliberately separate from paper_source_id (which only says where
    # the question text/options came from). This is the field that
    # stands between "a real official answer key" and "an LLM's best
    # guess at a subject-matter question it was never given the answer
    # to":
    #   "manual"        -- every question created by an admin/CSV/the AI
    #                       Question Generator (correct_option is always
    #                       author- or Gemini-authored as part of
    #                       generating the question itself, not guessed
    #                       after the fact) -- the pre-existing default,
    #                       so no existing question's meaning changes.
    #   "official_key"   -- matched against a real answer-key PDF/page
    #                       during paper ingestion; safe to auto-approve.
    #   "llm_guess"      -- the paper had no answer key, and Gemini was
    #                       asked to work out the correct option from the
    #                       question itself. NEVER auto-approved -- the
    #                       admin review UI must flag these for manual
    #                       confirmation before publish.
    answer_source = Column(String, nullable=False, default="manual", server_default="manual")

    # OCR/extraction confidence for a paper-ingested question (0.0-1.0) --
    # null for every non-ingested question. Low-confidence rows (garbled
    # OCR text, ambiguous option split, a diagram the parser can't see)
    # are what the review UI should surface first rather than auto-
    # approving alongside clean ones.
    confidence_score = Column(Numeric(3, 2), nullable=True)

    # Which page(s) of the source PDF this question was extracted from --
    # populated only for paper-ingested questions (mirrors
    # ExtractedQuestion.source_page_start/end in
    # app/schemas/paper_extraction.py); null for every other question.
    # Lets the paper review UI link straight to "{source_url}#page=N"
    # instead of re-deriving anything. Purely a persistence pass-through
    # of a value the extraction step already computes -- see
    # build_question_kwargs() in app/services/paper_persistence.py.
    source_page_start = Column(Integer, nullable=True)
    source_page_end = Column(Integer, nullable=True)

    # -- External question-bank import (app/services/mpcashews_import.py) --
    # Which external system this question was imported from (e.g.
    # "mpcashews") and that system's own id for it, so a re-run of the
    # importer updates the same row instead of duplicating it -- see the
    # unique constraint on (external_source, external_id) added in
    # alembic/versions/f7a2c9b4e1d6. Both null for every question created
    # any other way (manual, CSV, AI-generated, paper-ingested).
    external_source = Column(String, nullable=True)
    external_id = Column(String, nullable=True, index=True)

    quiz = relationship(
        "Quiz",
        back_populates="questions",
    )

    generation_batch = relationship(
        "AIQuestionBatch",
        back_populates="questions",
    )

    paper_source = relationship(
        "ExamPaperSource",
        back_populates="questions",
    )


class QuizQuestion(Base):
    """Membership of a Question in a Quiz.

    This is the single source of truth for "which questions does this quiz
    contain, and in what order" -- see app/services/question_bank.py, which
    every read/write path goes through instead of querying
    Question.quiz_id directly. That's what makes the Question Bank
    possible: the same Question row can have a QuizQuestion link in more
    than one quiz.

    Question.quiz_id is kept as informational "home" metadata only (which
    quiz a question was originally created for, shown in the bank UI) --
    it is never consulted to decide what a quiz actually contains.
    """

    __tablename__ = "quiz_questions"

    id = Column(Integer, primary_key=True, index=True)
    quiz_id = Column(Integer, ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id = Column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, index=True)
    order_index = Column(Integer, nullable=False, default=0, server_default="0")
    added_at = Column(DateTime, default=now_ist, nullable=False)

    quiz = relationship("Quiz")
    question = relationship("Question")

    __table_args__ = (
        UniqueConstraint("quiz_id", "question_id", name="uq_quiz_questions_quiz_question"),
    )


class QuestionSet(Base):
    """One generated set (e.g. "Set 3 of 10") drawn from a question bank.

    A generation run creates several of these sharing one batch_id, each
    built from the same rules_snapshot but non-overlapping questions (see
    QuestionSetItem's uniqueness below). A set is purely a bookkeeping/audit
    record until it's turned into an actual quiz -- see quiz_id.
    """

    __tablename__ = "question_sets"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # Same denormalized-org-id pattern as Quiz.organization_id -- lets an
    # org-wide Admin (see UserRole.ADMIN in app/models/user.py) list/review
    # every generated set across their organization's managers, not just
    # their own, with one indexed column instead of a join through users.
    # Nullable for the same migration-safety reason as the other
    # denormalized organization_id columns.
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    # Groups every set produced by one generate_sets() call, so "the 10 sets
    # I just made" can be listed/reviewed together before publishing.
    batch_id = Column(String, nullable=False, index=True)

    # Which question bank this was drawn from -- matches Question.category,
    # e.g. "Common Exam Bank".
    bank_category = Column(String, nullable=False)
    set_number = Column(Integer, nullable=False)

    # The exact per-unit/per-difficulty rules used to build this set, kept
    # verbatim for audit even if the admin's default rules change later.
    rules_snapshot = Column(JSON, nullable=False)

    # Set once an admin publishes this set as an actual quiz. Nullable
    # because a freshly generated set is just a draft pool of questions
    # until then. SET NULL (not CASCADE) so deleting the quiz doesn't
    # destroy the historical record of what was drawn and from where.
    quiz_id = Column(Integer, ForeignKey("quizzes.id", ondelete="SET NULL"), nullable=True, index=True)

    created_at = Column(DateTime, default=now_ist, nullable=False)

    owner = relationship("User")
    quiz = relationship("Quiz")
    items = relationship("QuestionSetItem", back_populates="question_set", cascade="all, delete-orphan")


class QuestionSetItem(Base):
    """One question drawn into one QuestionSet.

    The UniqueConstraint on question_id is the actual enforcement of "never
    reuse a question across sets" -- it's a hard DB-level guarantee, not
    just an application-level check, so it holds even under concurrent
    generation requests.
    """

    __tablename__ = "question_set_items"

    id = Column(Integer, primary_key=True, index=True)
    set_id = Column(Integer, ForeignKey("question_sets.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id = Column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, index=True)

    # Denormalized copy of which rule this question filled -- avoids a join
    # back through Question.tags/difficulty just to render "unit1 / easy"
    # in the review UI, and stays correct even if the question's own tags
    # are edited later.
    unit_tag = Column(String, nullable=False)
    difficulty = Column(String, nullable=False)

    question_set = relationship("QuestionSet", back_populates="items")
    question = relationship("Question")

    __table_args__ = (
        # A question, once drawn into any set, can never be drawn into
        # another -- across the whole bank, not just within one batch.
        UniqueConstraint("question_id", name="uq_question_used_once"),
    )


class AIQuestionBatch(Base):
    """One AI-generation run (Admin AI Question Generator page).

    Groups every draft `Question` produced by a single POST
    /admin/ai/generate call so the review UI can show "12 questions
    generated for Python / hard" as one card, and so "Approve all" has
    something to act on. Mirrors the QuestionSet/QuestionSetItem batching
    pattern above, but keyed by an integer id (one row per call) rather
    than a shared batch_id string, since there's exactly one batch per
    generation call here.
    """

    __tablename__ = "ai_question_batches"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    subject = Column(String, nullable=False)
    difficulty = Column(String, nullable=False)
    category = Column(String, nullable=True)
    question_types = Column(JSON, nullable=False, default=list, server_default="[]")
    requested_count = Column(Integer, nullable=False, default=0, server_default="0")
    generated_count = Column(Integer, nullable=False, default=0, server_default="0")
    tags = Column(JSON, nullable=False, default=list, server_default="[]")

    # ── Academic mapping (OBE) additions ──
    # Same additive/nullable contract as the Question columns of the same
    # names (see app/models/quiz.py Question class) -- optional context for
    # where a generation run's questions belong, not read by
    # generate_ai_questions()/generate_ai_questions_stream() in
    # app/services/ai_question_generator.py or by the /admin/ai/generate
    # routes yet. course_id is a real FK (SET NULL, not CASCADE, so
    # deleting a Course never deletes generation history); the other four
    # are free-text like their Question counterparts.
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="SET NULL"), nullable=True, index=True)
    topic = Column(String, nullable=True)
    co_code = Column(String, nullable=True)
    k_level = Column(String, nullable=True)
    assessment_type = Column(String, nullable=True)
    # Set once an admin publishes this batch's approved questions as an
    # actual quiz (see POST /admin/ai/batches/{id}/publish and
    # publish_batch_as_quiz() in app/services/question_bank.py) -- mirrors
    # QuestionSet.quiz_id above. SET NULL (not CASCADE) so deleting the
    # quiz never destroys the historical record of which batch it came
    # from.
    quiz_id = Column(Integer, ForeignKey("quizzes.id", ondelete="SET NULL"), nullable=True, index=True)
    # "generating" while the Gemini call is in flight, "completed" once
    # every requested question was generated and saved as a draft,
    # "partial" if some raw items failed validation and were skipped, or
    # "failed" if nothing could be generated/parsed at all -- see
    # generate_ai_questions() in app/services/ai_question_generator.py.
    # For source="paper_ocr" batches the same four values mean the same
    # thing, just produced by app/services/paper_ingestion.py's
    # OCR/Gemini-extraction pass instead of generate_ai_questions().
    status = Column(String, nullable=False, default="generating", server_default="generating")
    error_message = Column(Text, nullable=True)

    # Discriminates where this batch's draft Questions actually came from.
    # "ai_generation" (default) is every batch created before this column
    # existed and every batch from the Admin AI Question Generator/Chat --
    # entirely unchanged behaviour. "paper_ocr" is a batch produced by
    # ingesting a real previous-year paper (see ExamPaperSource in
    # app/models/paper_source.py and paper_source_id below) -- the model
    # was asked to *extract* the paper's existing questions, not invent
    # new ones. Deliberately a plain string (not a native enum), same
    # migration-safety reasoning as Quiz.quiz_type above.
    source = Column(String, nullable=False, default="ai_generation", server_default="ai_generation")

    # Which paper this batch was parsed from -- set only when
    # source="paper_ocr", always null for "ai_generation" batches. SET
    # NULL (not CASCADE) so deleting the ExamPaperSource audit row never
    # deletes the batch/questions it produced -- see
    # ExamPaperSource.batches for the reverse side.
    paper_source_id = Column(Integer, ForeignKey("exam_paper_sources.id", ondelete="SET NULL"), nullable=True, index=True)

    # -- Exam Paper Builder (app/models/paper_template.py) --
    # Which uploaded model paper (ExamPaperTemplate) this batch was
    # generated from, if any. SET NULL so deleting a template never
    # deletes the questions it produced.
    template_id = Column(Integer, ForeignKey("exam_paper_templates.id", ondelete="SET NULL"), nullable=True, index=True)
    # Snapshot of the paper layout used for this batch, kept verbatim so
    # the printed/downloaded paper (Word/PDF -- see app/services/
    # paper_export.py) still lays out the same sections even if the
    # template is edited or deleted later:
    #   {"title", "exam_name", "duration_minutes", "total_marks",
    #    "instructions": [...],
    #    "sections": [{"name", "instructions", "question_ids": [...]}]}
    # NULL for every ordinary AI-generation batch, which exports as one
    # flat section.
    paper_layout = Column(JSON, nullable=True)

    created_at = Column(DateTime, default=now_ist, nullable=False)

    owner = relationship("User")
    course = relationship("Course")
    quiz = relationship("Quiz")
    questions = relationship("Question", back_populates="generation_batch")
    paper_source = relationship("ExamPaperSource", back_populates="batches")


class AIConversation(Base):
    """One chat thread in the Admin AI Question Chat (POST /admin/ai/chat/...
    -- a conversational, alongside-not-replacing companion to the
    form-based AI Question Generator above). A conversation drives exactly
    one AIQuestionBatch of draft Questions: the admin talks in plain
    English ("generate 10 medium Python questions...", "make question 3
    harder", "delete question 7"), and each message is turned into
    structured actions against that batch -- see generate_chat_turn() in
    app/services/ai_chat.py.

    batch_id is nullable and set lazily: a conversation that's still just
    Q&A (no "generate" action yet) has no batch at all, so it never leaves
    an empty batch behind.
    """

    __tablename__ = "ai_conversations"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    # Short auto-derived label for the conversation list sidebar -- the
    # admin's first message, truncated. Purely cosmetic.
    title = Column(String, nullable=True)

    batch_id = Column(Integer, ForeignKey("ai_question_batches.id", ondelete="SET NULL"), nullable=True, index=True)

    created_at = Column(DateTime, default=now_ist, nullable=False)
    updated_at = Column(DateTime, default=now_ist, nullable=False)

    owner = relationship("User")
    batch = relationship("AIQuestionBatch")
    messages = relationship(
        "AIConversationMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AIConversationMessage.id",
    )


class AIConversationMessage(Base):
    """One turn in an AIConversation -- role="user" for what the admin typed,
    role="assistant" for Gemini's reply text.

    The structured actions a turn produced aren't stored verbatim here --
    their actual effect is just the Question rows themselves (created/
    edited/deleted against the conversation's batch). actions_summary is a
    short list of human-readable notes ("generated 6 questions", "updated
    question #3") purely so the transcript can show what happened when the
    conversation is reloaded, without re-deriving it from the DB diff.
    """

    __tablename__ = "ai_conversation_messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String, nullable=False)  # "user" | "assistant"
    content = Column(Text, nullable=False)
    actions_summary = Column(JSON, nullable=False, default=list, server_default="[]")
    created_at = Column(DateTime, default=now_ist, nullable=False)

    conversation = relationship("AIConversation", back_populates="messages")


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
    )

    # Set only for attempts taken through a public link (no account).
    guest_name = Column(String, nullable=True)
    guest_email = Column(String, nullable=True)

    quiz_id = Column(
        Integer,
        ForeignKey("quizzes.id"),
        nullable=False,
    )

    answers = Column(JSON, default=dict)

    score = Column(Integer, default=0)

    total = Column(Integer, default=0)

    submitted = Column(Boolean, default=False)

    started_at = Column(DateTime, default=now_ist)

    submitted_at = Column(DateTime, nullable=True)

    status = Column(String, nullable=False, default="in_progress", server_default="in_progress")
    # Student's chosen scoring mode for THIS attempt, set once at start and
    # never changed after -- "negative" (or null) grades every question
    # using its own Question.negative_marks exactly as before (unchanged
    # default behaviour), "no_negative" zeroes out negative marking for
    # this attempt only, regardless of what any question's negative_marks
    # is set to. See grade_question()'s ignore_negative param in
    # app/services/question_types.py. Currently surfaced to students only
    # as an explicit choice on NEET-tagged quizzes for self-registered
    # (org-less) accounts -- see POST /user/quizzes/{id}/start -- but
    # stored generically here so it isn't tied to any one exam.
    scoring_mode = Column(String, nullable=True)
    max_points = Column(Float, nullable=False, default=0, server_default="0")
    obtained_points = Column(Float, nullable=False, default=0, server_default="0")
    percentage = Column(Float, nullable=False, default=0, server_default="0")
    total_points = Column(Float, nullable=False, default=0, server_default="0")
    time_spent_seconds = Column(Integer, nullable=False, default=0, server_default="0")
    attempt_number = Column(Integer, nullable=False, default=1, server_default="1")
    passed = Column(Boolean, nullable=True)
    auto_submitted = Column(Boolean, nullable=False, default=False, server_default="false")
    correct_answers = Column(Integer, nullable=False, default=0, server_default="0")
    incorrect_answers = Column(Integer, nullable=False, default=0, server_default="0")
    partial_answers = Column(Integer, nullable=False, default=0, server_default="0")
    unanswered_questions = Column(Integer, nullable=False, default=0, server_default="0")
    # Ordered ids and bookmarks belong to the attempt, preventing a refresh
    # from creating a different exam.
    question_order = Column(JSON, nullable=False, default=list, server_default="[]")
    bookmarks = Column(JSON, nullable=False, default=list, server_default="[]")

    # How long (seconds) the student spent on each question -- {"<question_id>": 12.4, ...}.
    # Populated client-side (time between a question becoming current and the
    # student navigating away/submitting -- see TakeQuiz.jsx/PublicTakeQuiz.jsx)
    # and merged in on every progress save + the final submit, same shape as
    # `answers`. Informational only -- never used for scoring/timers.
    question_times = Column(JSON, nullable=False, default=dict, server_default="{}")

    # Manual grades for non-autograded questions (currently: essay).
    # Shape: {"<question_id>": {"points": 4.5, "feedback": "..."}}
    # Populated by an admin via POST /admin/attempts/{id}/grade once the
    # attempt's status is "grading_pending"; moves status to "graded".
    manual_grades = Column(JSON, nullable=False, default=dict, server_default="{}")

    user = relationship(
        "User",
        back_populates="attempts",
    )

    quiz = relationship(
        "Quiz",
        back_populates="attempts",
    )

    activity_events = relationship(
        "AttemptActivity",
        back_populates="attempt",
        cascade="all, delete-orphan",
        order_by="AttemptActivity.created_at",
    )

    __table_args__ = (
        # Prevent multiple unsubmitted attempts for the same user+quiz.
        # We can't use a simple UNIQUE(user_id, quiz_id) because a user
        # is allowed to have multiple *submitted* attempts (retakes).
        # The partial unique index below only enforces uniqueness while
        # submitted=False, which is exactly what we need.
        # NOTE: create_all won't create this index on an already-existing
        # table; the raw SQL migration in database.py handles that case.
        Index(
            "uq_quiz_attempt_active",
            "user_id",
            "quiz_id",
            unique=True,
            postgresql_where=Column("submitted") == False,  # noqa: E712
        ),
    )


class AttemptActivity(Base):
    """Non-invasive audit events recorded during an exam attempt."""

    __tablename__ = "attempt_activities"

    id = Column(Integer, primary_key=True, index=True)
    attempt_id = Column(Integer, ForeignKey("quiz_attempts.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)
    metadata_json = Column(JSON, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime, default=now_ist, nullable=False, index=True)

    attempt = relationship("QuizAttempt", back_populates="activity_events")


class GroupMember(Base):
    __tablename__ = "group_members"

    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    student_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at = Column(DateTime, default=now_ist, nullable=False)

    group = relationship("Group", back_populates="members")
    student = relationship("User", back_populates="group_memberships")


class Group(Base):
    __tablename__ = "groups"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # Same denormalized-org-id pattern as Quiz.organization_id.
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    invite_token = Column(String, nullable=True, unique=True, index=True)
    invitation_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    invitation_expires_at = Column(DateTime, nullable=True)
    # Optional cap on how many times invite_token may be used to join.
    # None means unlimited. Reset to 0 whenever the token is rotated
    # (regenerated) so a new link always starts with a fresh budget.
    invitation_max_uses = Column(Integer, nullable=True)
    invitation_use_count = Column(Integer, nullable=False, default=0, server_default="0")
    # "Open" group (e.g. NEET2026): listed to every signed-in user --
    # including self-registered accounts with no organization -- who can
    # join it themselves from the Groups page, no invite link needed.
    # Independent of invite_token: an open group can also still have an
    # invite link. Members join like any other member (GroupMember row), so
    # every assigned quiz becomes available to them through the normal
    # group-assignment rules in app/services/quiz_access.py.
    is_open = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    # Group chat (see app/routers/group_chat.py / GroupMessage in
    # app/models/group_chat.py): off by default; the group's owner (or an org
    # admin) turns it on. Members and the group's managers can read and post
    # only while it is on; the messages themselves are kept when it is
    # switched off.
    chat_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime, default=now_ist, nullable=False)
    updated_at = Column(DateTime, default=now_ist, nullable=False)

    owner = relationship("User", back_populates="owned_groups")
    members = relationship("GroupMember", back_populates="group", cascade="all, delete-orphan")
    assignments = relationship("TestAssignment", back_populates="group", cascade="all, delete-orphan")


class TestAssignment(Base):
    __tablename__ = "test_assignments"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # Same denormalized-org-id pattern as Quiz.organization_id.
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    quiz_id = Column(Integer, ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True, index=True)
    assigned_at = Column(DateTime, default=now_ist, nullable=False)
    due_at = Column(DateTime, nullable=True)
    status = Column(String, nullable=False, default="assigned", server_default="assigned")
    available_from = Column(DateTime, nullable=True)
    available_until = Column(DateTime, nullable=True)
    max_attempts = Column(Integer, nullable=True)
    time_limit_minutes = Column(Integer, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    owner = relationship("User", foreign_keys=[owner_id])
    quiz = relationship("Quiz", back_populates="assignments")
    student = relationship("User", foreign_keys=[student_id])
    group = relationship("Group", back_populates="assignments")

    __table_args__ = (
        # A group should be assigned to a quiz once. Unlike a unique quiz_id
        # this permits the same quiz to be assigned to multiple groups.
        UniqueConstraint("quiz_id", "group_id", name="uq_test_assignment_quiz_group"),
    )
