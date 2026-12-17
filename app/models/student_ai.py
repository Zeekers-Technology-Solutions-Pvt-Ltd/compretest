"""Student AI Practice -- NEET questions that a self-registered student
generates for themselves (app/routers/student_ai.py).

Deliberately separate from the admin `Question` / `AIQuestionBatch` tables:
these are private, per-student practice questions. They must never show up
in an admin's Question Bank, be pulled into a quiz, or be visible to any
other student. Everything here is owned by exactly one user (user_id) and
deleted with that user.
"""
from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text,
)

from app.database import Base
from app.models.quiz import now_ist


class StudentAIBatch(Base):
    """One "Generate" click. Also the unit the daily quota is counted on."""

    __tablename__ = "student_ai_batches"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_slug = Column(String, nullable=False, default="neet", server_default="neet")
    subject = Column(String, nullable=False)
    # Null when the student asked for the whole subject or for "my weak areas".
    chapter = Column(String, nullable=True)
    difficulty = Column(String, nullable=False)
    focus_weak_areas = Column(Boolean, nullable=False, default=False, server_default="false")
    requested_count = Column(Integer, nullable=False, default=0, server_default="0")
    generated_count = Column(Integer, nullable=False, default=0, server_default="0")
    # Raw items the model returned that were thrown away (bad shape, low
    # answer-confidence, or the verifier disagreed with the answer key).
    dropped_count = Column(Integer, nullable=False, default=0, server_default="0")
    # "generating" | "completed" | "partial" | "failed" -- same meaning as
    # AIQuestionBatch.status.
    status = Column(String, nullable=False, default="generating", server_default="generating")
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=now_ist, nullable=False, index=True)


class StudentAIQuestion(Base):
    """One generated NEET multiple-choice question (always exactly 4 options)."""

    __tablename__ = "student_ai_questions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("student_ai_batches.id", ondelete="SET NULL"), nullable=True, index=True)
    exam_slug = Column(String, nullable=False, default="neet", server_default="neet")

    subject = Column(String, nullable=False)
    chapter = Column(String, nullable=False)
    difficulty = Column(String, nullable=False)  # easy | medium | hard

    text = Column(Text, nullable=False)
    options = Column(JSON, nullable=False, default=list, server_default="[]")
    correct_option = Column(Integer, nullable=False)
    explanation = Column(Text, nullable=True)

    # 0-100: estimated chance a question on this concept, in this style,
    # appears in NEET-UG. AI estimate, clamped per difficulty and blended
    # with previous-year-paper chapter frequency when we have enough data
    # -- see calibrate_likelihood() in app/services/student_ai_generator.py.
    exam_likelihood = Column(Integer, nullable=False, default=50, server_default="50")
    # "model_only" | "model+pyq_history" -- how exam_likelihood was derived.
    likelihood_basis = Column(String, nullable=False, default="model_only", server_default="model_only")
    # 0-100: how sure we are the keyed answer is right (model self-rating,
    # averaged with an independent second solve when verified is true).
    answer_confidence = Column(Integer, nullable=False, default=0, server_default="0")
    # "in_syllabus" | "beyond_syllabus" (only ever the latter for hard).
    syllabus_status = Column(String, nullable=False, default="in_syllabus", server_default="in_syllabus")
    # True when an independent second Gemini pass agreed with the answer key.
    verified = Column(Boolean, nullable=False, default=False, server_default="false")
    # Student flagged this question as wrong/unclear.
    reported = Column(Boolean, nullable=False, default=False, server_default="false")

    # Repeat tracking (see find_repeat() in app/services/student_ai_generator.py):
    # how many times the AI produced this same / near-identical question
    # again for this student, whether the repeat was skipped or kept.
    repeat_count = Column(Integer, nullable=False, default=0, server_default="0")
    # Set only on a repeat that was KEPT (student turned "avoid repeats"
    # off): the earlier question it repeats.
    repeat_of_id = Column(
        Integer, ForeignKey("student_ai_questions.id", ondelete="SET NULL"), nullable=True, index=True,
    )

    created_at = Column(DateTime, default=now_ist, nullable=False)

    __table_args__ = (
        Index("ix_student_ai_questions_user_created", "user_id", "created_at"),
    )


class StudentAIAnswer(Base):
    """One time a student answered (or gave up on) a practice question.
    A question can be answered repeatedly; stats use the latest answer."""

    __tablename__ = "student_ai_answers"

    id = Column(Integer, primary_key=True, index=True)
    question_id = Column(Integer, ForeignKey("student_ai_questions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # NULL means "show me the answer" (gave up) -- never counted as an
    # attempt in the stats.
    selected_option = Column(Integer, nullable=True)
    is_correct = Column(Boolean, nullable=False, default=False, server_default="false")
    seconds = Column(Float, nullable=True)
    created_at = Column(DateTime, default=now_ist, nullable=False)


class StudentAIQuizSession(Base):
    """One submitted timed self-quiz (SelfQuiz in the frontend): the summary
    the student sees on the result screen, kept so past quizzes and score /
    speed trends can be reviewed later. The per-question answers are also
    recorded individually in student_ai_answers; `details` keeps this
    session's own snapshot of them."""

    __tablename__ = "student_ai_quiz_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    question_count = Column(Integer, nullable=False, default=0, server_default="0")
    correct_count = Column(Integer, nullable=False, default=0, server_default="0")
    wrong_count = Column(Integer, nullable=False, default=0, server_default="0")
    skipped_count = Column(Integer, nullable=False, default=0, server_default="0")
    # NEET marking: +4 correct, and -1 wrong when negative_marking is on.
    negative_marking = Column(Boolean, nullable=False, default=True, server_default="true")
    score = Column(Float, nullable=False, default=0, server_default="0")
    max_score = Column(Float, nullable=False, default=0, server_default="0")
    time_limit_seconds = Column(Integer, nullable=False, default=0, server_default="0")
    time_used_seconds = Column(Float, nullable=False, default=0, server_default="0")
    # [{question_id, selected_option, is_correct, seconds}]
    details = Column(JSON, nullable=False, default=list, server_default="[]")
    created_at = Column(DateTime, default=now_ist, nullable=False)

    __table_args__ = (
        Index("ix_student_ai_quiz_sessions_user_created", "user_id", "created_at"),
    )


class StudentAIWritten(Base):
    """An essay / coding practice question and the student's graded attempt.
    Kept apart from the multiple-choice tables so those stay untouched."""
    __tablename__ = "student_ai_written"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    exam = Column(String, nullable=False, default="General practice")
    topic = Column(String, nullable=False)
    kind = Column(String, nullable=False)            # essay | code
    difficulty = Column(String, nullable=False)      # easy | medium | hard
    marks = Column(Integer, nullable=False, default=5)
    prompt = Column(Text, nullable=False)
    model_answer = Column(Text, nullable=True)
    rubric = Column(JSON, nullable=False, default=list)
    answer_text = Column(Text, nullable=True)
    verdict = Column(String, nullable=True)          # correct | partial | incorrect
    score = Column(Float, nullable=True)
    feedback = Column(Text, nullable=True)
    seconds = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=now_ist, nullable=False, index=True)
    answered_at = Column(DateTime, nullable=True)
