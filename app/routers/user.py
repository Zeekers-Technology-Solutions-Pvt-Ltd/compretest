from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from datetime import datetime, timedelta
import logging
import random
from zoneinfo import ZoneInfo
from typing import List, Optional

from app.database import get_db
from app.models.quiz import Quiz, Question, QuizAttempt, AttemptActivity, QuizType, Group, GroupMember
from app.models.user import User
from app.models.organization import Organization
from app.models.exam import Exam
from app.schemas.quiz import (
    QuizOut, QuizDetail, SubmitAnswers, AttemptProgressUpdate, AttemptActivityCreate,
    AttemptActivityOut, AttemptOut, AttemptResult, TestInstructionsOut,
    GroupInviteOut, GroupInviteJoinRequest, GroupOut, GroupMemberOut, AttemptStartOut,
    QuestionOutWithAnswer, OpenGroupOut, AttemptStartRequest,
)
from app.schemas.exam import ExamInsightsOut, StudentAnalysisOut, AiStudySummaryOut
from app.core.security import get_current_user
from app.core import email_client
from app.services import org_email
from app.services import email_templates
from app.ws_manager import manager
from app.services.question_types import score_attempt, compute_answer_status
from app.services.quiz_access import can_user_access_quiz, can_user_access_quizzes_bulk, require_quiz_access
from app.services import question_bank
from app.services.percentile import compute_quiz_percentiles
from app.services.proctoring_sessions import close_active_sessions
from app.services.student_insights import load_records as load_insight_records, analyze as analyze_insights, load_all_records as load_all_insight_records

logger = logging.getLogger(__name__)

# How early a student can open the Test Instructions screen and pass
# through fullscreen/camera checks before a quiz's scheduled_start —
# lets them get set up in a waiting room (with a live countdown, see
# frontend TakeQuiz.jsx) instead of only being let in at the exact second,
# like a real placement exam.
START_LEAD = timedelta(seconds=60)
# Small clock-drift allowance on the actual attempt-creation call, since
# the frontend's own countdown fires off the *client's* clock.
START_GRACE = timedelta(seconds=5)


def _safe_send_result_email(**kwargs):
    """Sync wrapper run by BackgroundTasks (which threadpools a plain sync
    callable automatically) -- this is what actually makes the email
    fire-and-forget. Previously _maybe_email_result awaited
    run_in_threadpool(...) directly inside the request itself, so the
    student's submit click sat there for however long the SMTP
    connect+login+send took (each smtplib call has a 15s socket timeout --
    see app/core/email_client.py) before the response could return. Never
    raises, same contract email_client's send_* functions document. Sends
    pre-rendered content (see _maybe_email_result below, which resolves
    the org's own "result" template -- or the built-in default -- via
    app/services/email_templates.py before queuing this) rather than
    building it here, since template lookup needs the async db session
    this sync/threadpooled function doesn't have.
    """
    try:
        email_client.send_custom_email(**kwargs)
    except Exception:
        logger.exception("Failed to send result email to %s", kwargs.get("to_email"))


def _safe_send_submission_ack(**kwargs):
    try:
        email_client.send_custom_email(**kwargs)
    except Exception:
        logger.exception("Failed to send submission acknowledgement email to %s", kwargs.get("to_email"))


async def _maybe_email_result(db: AsyncSession, quiz: Quiz, attempt: QuizAttempt, to_email: Optional[str], to_name: Optional[str], background_tasks: BackgroundTasks):
    """Queues the quiz-result email to send AFTER the response is returned
    (see _safe_send_result_email above) -- never blocks or fails a
    student's submission. No-ops silently if the admin hasn't turned this
    on for the quiz, or SMTP isn't configured. Sends via the quiz's own
    organization's SMTP settings if configured (see
    app/services/org_email.py), falling back to the platform-wide .env
    config otherwise. Content comes from the org's own customized "result"
    template if they've set one (see app/services/email_templates.py),
    otherwise the built-in default -- except when the admin has turned
    show_results off for this quiz, which always uses a fixed minimal
    confirmation instead of the customizable template (see
    email_templates.result_context's docstring for why: never let an
    org's own customization accidentally leak a score the admin explicitly
    chose to hide)."""
    if not quiz or not quiz.send_result_email or not to_email:
        return
    smtp_config = await org_email.get_org_smtp_config(db, quiz.organization_id)
    if not email_client.is_configured(smtp_config):
        logger.warning("send_result_email is on for quiz %s but SMTP is not configured", quiz.id)
        return
    if quiz.show_results:
        subject, text_body, html_body = await email_templates.render_template(
            db, quiz.organization_id, "result",
            email_templates.result_context(
                to_name, quiz.title, attempt.percentage, attempt.obtained_points,
                attempt.max_points, quiz.passing_percentage, attempt.passed,
            ),
        )
    else:
        subject = f'Your result for "{quiz.title}"'
        text_body = (
            f"Hi {to_name or 'there'},\n\n"
            f"Thanks for completing \"{quiz.title}\". Your submission has been recorded.\n"
            f"Results for this test are not shown automatically \u2014 your instructor will "
            f"share them separately if applicable.\n"
        )
        html_body = (
            f"<p>Hi {to_name or 'there'},</p>"
            f"<p>Thanks for completing <strong>{quiz.title}</strong>. Your submission has been recorded.</p>"
            f"<p>Results for this test are not shown automatically \u2014 your instructor will "
            f"share them separately if applicable.</p>"
        )
    background_tasks.add_task(
        _safe_send_result_email,
        to_email=to_email, subject=subject, text_body=text_body, html_body=html_body,
        smtp_config=smtp_config,
    )


async def _send_submission_ack(db: AsyncSession, quiz: Optional[Quiz], to_email: Optional[str], to_name: Optional[str], background_tasks: BackgroundTasks):
    """Queues the "your submission was received" confirmation to send AFTER
    the response is returned -- unlike _maybe_email_result above, this is
    NOT gated by quiz.send_result_email (that toggle only controls whether
    a *score* gets emailed; this has no score in it, so it's always sent
    regardless of that setting). Still requires SMTP to actually be
    configured. Content comes from the org's own customized
    "submission_ack" template if they've set one (see
    app/services/email_templates.py), otherwise the built-in default.
    """
    if not to_email:
        return
    smtp_config = await org_email.get_org_smtp_config(db, quiz.organization_id if quiz else None)
    if not email_client.is_configured(smtp_config):
        logger.warning("Could not send submission acknowledgement for attempt -- SMTP is not configured")
        return
    subject, text_body, html_body = await email_templates.render_template(
        db, quiz.organization_id if quiz else None, "submission_ack",
        {"to_name": to_name or "there", "quiz_title": quiz.title if quiz else "your test"},
    )
    background_tasks.add_task(
        _safe_send_submission_ack,
        to_email=to_email, subject=subject, text_body=text_body, html_body=html_body,
        smtp_config=smtp_config,
    )

router = APIRouter(prefix="/user", tags=["User"])

IST = ZoneInfo("Asia/Kolkata")


def now_ist():
    return datetime.now(IST)


def normalize_ist(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def to_naive(dt):
    if dt is None:
        return None
    return dt.replace(tzinfo=None)


def enrich_attempt(attempt: QuizAttempt, quiz: Optional[Quiz], user: Optional[User] = None, percentile: Optional[float] = None) -> dict:
    # Percentile is only meaningful once results are actually visible to
    # the student -- same gate as score/percentage elsewhere in this file.
    show_results = bool(quiz.show_results) if quiz else True
    # AI-marked attempts stay hidden from students until a teacher reviews them.
    ai_hold = attempt.status == "ai_graded"
    return {
        "id": attempt.id,
        "quiz_id": attempt.quiz_id,
        "user_id": attempt.user_id,
        "score": attempt.score,
        "total": attempt.total,
        "submitted": attempt.submitted,
        "started_at": attempt.started_at,
        "submitted_at": attempt.submitted_at,
        "quiz_title": quiz.title if quiz else None,
        "difficulty": quiz.difficulty.value if quiz else None,
        "username": user.username if user else None,
        "status": "grading_pending" if ai_hold else attempt.status,
        "max_points": getattr(attempt, "max_points", 0) or 0,
        "obtained_points": getattr(attempt, "obtained_points", 0) or 0,
        "percentage": attempt.percentage,
        "total_points": attempt.total_points,
        "time_spent_seconds": attempt.time_spent_seconds,
        "attempt_number": attempt.attempt_number,
        "passed": None if ai_hold else attempt.passed,
        "auto_submitted": attempt.auto_submitted,
        "correct_answers": getattr(attempt, "correct_answers", 0) or 0,
        "incorrect_answers": getattr(attempt, "incorrect_answers", 0) or 0,
        "partial_answers": getattr(attempt, "partial_answers", 0) or 0,
        "unanswered_questions": getattr(attempt, "unanswered_questions", 0) or 0,
        "question_order": attempt.question_order or [],
        "bookmarks": attempt.bookmarks or [],
        "question_times": attempt.question_times or {},
        "scoring_mode": attempt.scoring_mode,
        "percentile": percentile if show_results else None,
        "show_results": show_results,
    }


def attempt_deadline(attempt: QuizAttempt, quiz: Quiz):
    if not quiz.duration_minutes:
        return None
    return normalize_ist(attempt.started_at).timestamp() + quiz.duration_minutes * 60


async def _record_attempt_event(db: AsyncSession, attempt_id: int, event_type: str, metadata: Optional[dict] = None):
    db.add(AttemptActivity(
        attempt_id=attempt_id,
        event_type=event_type,
        metadata_json=metadata or {},
    ))


def ensure_attempt_open(attempt: QuizAttempt, quiz: Quiz):
    deadline = attempt_deadline(attempt, quiz)
    if deadline and now_ist().timestamp() >= deadline:
        raise HTTPException(409, "Test duration has expired. Submit the answers that were already saved.")


def _finalize_attempt(attempt: QuizAttempt, quiz: Quiz, questions, status_if_clean: str, at_timestamp: float):
    """Score `attempt` against `questions` and close it out. Shared by the
    student-triggered submit flow and the backend's own lazy-expiry reaper
    so both paths compute the score identically.

    `status_if_clean` is the status to use when there's nothing awaiting
    manual grading; if any essay/manually-graded answers were given, the
    attempt always lands on "grading_pending" regardless of how it ended.
    """
    answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    summary = score_attempt(questions, answers, ignore_negative=(attempt.scoring_mode == "no_negative"))
    attempt.score = summary["correct_answers"]
    attempt.total = summary["gradable_questions"]
    attempt.max_points = summary["max_points"]
    attempt.obtained_points = summary["earned_points"]
    attempt.total_points = summary["max_points"]
    attempt.percentage = round((summary["earned_points"] / summary["max_points"] * 100) if summary["max_points"] else 0, 2)
    attempt.passed = attempt.percentage >= quiz.passing_percentage if not summary["essay_pending"] else None
    attempt.time_spent_seconds = max(0, int(at_timestamp - normalize_ist(attempt.started_at).timestamp()))
    attempt.status = "grading_pending" if summary["essay_pending"] else status_if_clean
    attempt.submitted = True
    attempt.submitted_at = to_naive(datetime.fromtimestamp(at_timestamp, IST))
    attempt.correct_answers = summary["correct_answers"]
    attempt.incorrect_answers = summary["incorrect_answers"]
    attempt.partial_answers = summary["partial_answers"]
    attempt.unanswered_questions = summary["unanswered_questions"]
    return summary["essay_pending"]


async def finalize_if_expired(db: AsyncSession, attempt: QuizAttempt, quiz: Quiz):
    """Backend-authoritative timer enforcement.

    If `attempt` is still open but its deadline has already passed, grade
    it right now using whatever was last autosaved and close it out as
    "expired" (or "grading_pending" if it contains essay answers). This is
    what actually prevents a student from continuing to answer questions
    past the time limit — the React countdown is cosmetic only; every
    write path re-checks the deadline against this function before doing
    anything else.

    Returns True if the attempt was just finalized here.
    """
    if attempt.submitted:
        return False
    deadline = attempt_deadline(attempt, quiz)
    if not deadline or now_ist().timestamp() < deadline:
        return False
    questions = await question_bank.list_quiz_questions(db, quiz.id)
    await _record_attempt_event(db, attempt.id, "time_expired", {"deadline": deadline})
    _finalize_attempt(attempt, quiz, questions, status_if_clean="expired", at_timestamp=deadline)
    attempt.auto_submitted = True
    await _record_attempt_event(db, attempt.id, "auto_submitted", {"reason": "time_expired"})
    await close_active_sessions(db, attempt.id)
    await db.commit()
    await db.refresh(attempt)
    return True


async def attempt_stats(db: AsyncSession, quiz: Quiz, user_id: int):
    """Completed-attempt count + effective cap for this student/quiz.

    Retakes off → exactly one completed attempt is allowed regardless of
    max_attempts (mirrors the check in start_quiz). Retakes on → capped at
    max_attempts.
    """
    completed = (await db.execute(
        select(func.count(QuizAttempt.id)).where(
            QuizAttempt.user_id == user_id,
            QuizAttempt.quiz_id == quiz.id,
            QuizAttempt.submitted.is_(True),
        )
    )).scalar() or 0
    effective_max = quiz.max_attempts if quiz.allow_retakes else 1
    remaining = max(0, effective_max - completed)
    return completed, effective_max, remaining


@router.get("/quizzes", response_model=List[QuizOut])
async def available_quizzes(
    difficulty: Optional[str] = None,
    subject: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = select(Quiz).where(Quiz.is_active == True, Quiz.quiz_type == QuizType.scheduled.value)
    if difficulty:
        q = q.where(Quiz.difficulty == difficulty)
    if subject:
        q = q.where(Quiz.subject == subject)
    result = await db.execute(q)
    # Bulk access filter + bulk question-count lookup -- this used to run
    # can_user_access_quiz() (a query per group-audience quiz) AND
    # count_quiz_questions() (a query per quiz, full stop) in a per-quiz
    # loop, so the student dashboard's quiz list cost roughly 2 extra
    # round trips per quiz on top of the initial SELECT. See
    # can_user_access_quizzes_bulk() in app/services/quiz_access.py and
    # count_questions_for_quizzes() in app/services/question_bank.py,
    # both written to collapse exactly this kind of N+1 into one query.
    quizzes = await can_user_access_quizzes_bulk(db, current_user.id, result.scalars().all())
    counts = await question_bank.count_questions_for_quizzes(db, [quiz.id for quiz in quizzes])
    # Batch-resolve exam_id -> slug (e.g. "neet") in one query, same
    # N+1-avoidance rationale as counts above -- lets the sidebar/quizzes
    # page filter to a specific exam's quizzes without a dedicated route.
    exam_ids = {quiz.exam_id for quiz in quizzes if quiz.exam_id}
    slug_by_exam_id = {}
    if exam_ids:
        slug_by_exam_id = dict((await db.execute(
            select(Exam.id, Exam.slug).where(Exam.id.in_(exam_ids))
        )).all())
    out = []
    for quiz in quizzes:
        quiz.question_count = counts.get(quiz.id, 0)
        item = QuizOut.model_validate(quiz)
        item.exam_slug = slug_by_exam_id.get(quiz.exam_id)
        out.append(item)
    return out


@router.get("/quizzes/{quiz_id}", response_model=QuizDetail)
async def get_quiz(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Quiz).where(Quiz.id == quiz_id, Quiz.is_active == True, Quiz.quiz_type == QuizType.scheduled.value)
    )
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    await require_quiz_access(db, current_user.id, quiz)
    now = now_ist()
    end = normalize_ist(quiz.scheduled_end)
    if end and now > end:
        raise HTTPException(403, "Quiz time has ended")
    question_count = await question_bank.count_quiz_questions(db, quiz_id)
    return QuizDetail(
        id=quiz.id,
        title=quiz.title,
        description=quiz.description,
        difficulty=quiz.difficulty,
        subject=quiz.subject,
        topic=quiz.topic,
        quiz_type=quiz.quiz_type,
        scheduled_start=quiz.scheduled_start,
        scheduled_end=quiz.scheduled_end,
        is_active=quiz.is_active,
        created_at=quiz.created_at,
        question_count=question_count,
        instructions=quiz.instructions,
        duration_minutes=quiz.duration_minutes,
        status=quiz.status,
        passing_percentage=quiz.passing_percentage,
        max_attempts=quiz.max_attempts,
        allow_retakes=quiz.allow_retakes,
        randomize_questions=quiz.randomize_questions,
        randomize_answers=quiz.randomize_answers,
        random_question_count=quiz.random_question_count,
        show_results=quiz.show_results,
        show_answers=quiz.show_answers,
        instant_feedback=quiz.instant_feedback,
        allow_navigation=quiz.allow_navigation,
        allow_bookmarking=quiz.allow_bookmarking,
        allow_question_review=quiz.allow_question_review,
        security_settings=quiz.security_settings,
        is_public=quiz.is_public,
        public_slug=quiz.public_slug,
        proctoring=quiz.proctoring,
        device_restriction=quiz.device_restriction,
        questions=[],
    )


@router.get("/quizzes/{quiz_id}/instructions", response_model=TestInstructionsOut)
async def quiz_instructions(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Test Instructions screen — shown between "Available Tests" and
    "Start Test". Read-only: never creates an attempt, never leaks answer
    keys, but does eagerly settle any stale in-progress attempt so the
    "attempts remaining" figure shown here is always accurate."""
    result = await db.execute(
        select(Quiz).where(Quiz.id == quiz_id, Quiz.is_active == True, Quiz.quiz_type == QuizType.scheduled.value)
    )
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    await require_quiz_access(db, current_user.id, quiz)

    question_count = await question_bank.count_quiz_questions(db, quiz_id)

    now = now_ist()
    start = normalize_ist(quiz.scheduled_start)
    end = normalize_ist(quiz.scheduled_end)

    # Settle a stale attempt (if any) before counting, so a student who
    # walked away mid-test sees an up to date "attempts remaining".
    existing = (await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.user_id == current_user.id,
            QuizAttempt.quiz_id == quiz_id,
            QuizAttempt.submitted.is_(False),
        )
    )).scalar_one_or_none()
    if existing:
        await finalize_if_expired(db, existing, quiz)
        if existing.submitted:
            existing = None

    completed, effective_max, remaining = await attempt_stats(db, quiz, current_user.id)

    can_start = True
    block_reason = None
    if start and now < start - START_LEAD:
        can_start = False
        block_reason = f"This test opens at {start.isoformat()}"
    elif end and now > end:
        can_start = False
        block_reason = "This test's scheduled window has ended"
    elif not existing and remaining <= 0:
        can_start = False
        block_reason = "Retakes are not allowed for this test" if not quiz.allow_retakes and completed else "Maximum attempts reached"

    exam_slug = None
    if quiz.exam_id:
        exam_slug = (await db.execute(select(Exam.slug).where(Exam.id == quiz.exam_id))).scalar_one_or_none()

    return TestInstructionsOut(
        id=quiz.id,
        title=quiz.title,
        description=quiz.description,
        instructions=quiz.instructions,
        before_you_begin_notes=quiz.before_you_begin_notes or [],
        subject=quiz.subject,
        topic=quiz.topic,
        difficulty=quiz.difficulty,
        question_count=question_count,
        duration_minutes=quiz.duration_minutes,
        passing_percentage=quiz.passing_percentage,
        max_attempts=effective_max,
        allow_retakes=quiz.allow_retakes,
        attempts_used=completed,
        attempts_remaining=remaining,
        allow_bookmarking=quiz.allow_bookmarking,
        allow_navigation=quiz.allow_navigation,
        scheduled_start=quiz.scheduled_start,
        scheduled_end=quiz.scheduled_end,
        can_start=can_start,
        block_reason=block_reason,
        has_in_progress_attempt=bool(existing),
        in_progress_attempt_id=existing.id if existing else None,
        exam_slug=exam_slug,
        in_progress_scoring_mode=existing.scoring_mode if existing else None,
    )


async def _load_questions_in_order(db: AsyncSession, question_ids: list[int]):
    if not question_ids:
        return []
    result = await db.execute(select(Question).where(Question.id.in_(question_ids)))
    by_id = {q.id: q for q in result.scalars().all()}
    return [by_id[qid] for qid in question_ids if qid in by_id]


async def _select_random_question_ids(db: AsyncSession, quiz: Quiz) -> list[int]:
    ids = await question_bank.list_quiz_question_ids(
        db, quiz.id, category_in=quiz.random_question_categories or None
    )
    if quiz.random_question_count and quiz.random_question_count > 0 and quiz.random_question_count < len(ids):
        ids = random.sample(ids, quiz.random_question_count)
    if quiz.randomize_questions:
        random.shuffle(ids)
    return ids


@router.post("/quizzes/{quiz_id}/start", response_model=AttemptStartOut, status_code=201)
async def start_quiz(
    quiz_id: int,
    data: AttemptStartRequest = AttemptStartRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Quiz).where(Quiz.id == quiz_id, Quiz.is_active == True, Quiz.quiz_type == QuizType.scheduled.value))
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    assignment = await require_quiz_access(db, current_user.id, quiz)
    now = now_ist()
    start = normalize_ist(quiz.scheduled_start)
    end = normalize_ist(quiz.scheduled_end)
    if start and now < start - START_GRACE:
        raise HTTPException(403, {"message": "Quiz not started yet", "start_time": start.isoformat()})
    if end and now > end:
        raise HTTPException(403, "Quiz time has ended")

    # Try to find an existing unsubmitted attempt first.
    existing = await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.user_id == current_user.id,
            QuizAttempt.quiz_id == quiz_id,
            QuizAttempt.submitted.is_(False),
        )
    )
    attempt = existing.scalar_one_or_none()
    if attempt:
        # Backend-authoritative timer: if this attempt's clock already ran
        # out (e.g. the student closed the tab and came back later), settle
        # it now instead of trusting a client that never checked back in.
        if await finalize_if_expired(db, attempt, quiz):
            attempt = None
        else:
            await _record_attempt_event(db, attempt.id, "test_resumed", {"via": "start_endpoint"})
            await db.commit()
            questions = await _load_questions_in_order(db, attempt.question_order or [])
            return AttemptStartOut(**enrich_attempt(attempt, quiz, current_user), questions=questions)

    completed_attempts, effective_max, remaining = await attempt_stats(db, quiz, current_user.id)
    if assignment and assignment.max_attempts is not None:
        effective_max = assignment.max_attempts
        remaining = max(0, effective_max - completed_attempts)
    if completed_attempts and not quiz.allow_retakes:
        raise HTTPException(403, "Retakes are not allowed for this test")
    if remaining <= 0:
        raise HTTPException(403, "Maximum attempts reached")

    question_order = await _select_random_question_ids(db, quiz)

    # No existing attempt — create one.
    # Wrap in try/except: two concurrent /start requests (e.g. from
    # Promise.all on the frontend) can both pass the SELECT above and then
    # race to INSERT. The unique index lets only one win; the loser gets an
    # IntegrityError which we recover from by simply re-fetching the row
    # the winner just created.
    attempt = QuizAttempt(
        user_id=current_user.id,
        quiz_id=quiz_id,
        answers={},
        score=0,
        total=0,
        submitted=False,
        started_at=to_naive(now),
        status="in_progress",
        attempt_number=completed_attempts + 1,
        question_order=question_order,
        bookmarks=[],
        # Locked in for the life of this attempt -- see
        # QuizAttempt.scoring_mode. A resumed attempt (the branch above)
        # never reaches here, so this never overwrites a choice already
        # made when the attempt was first created.
        scoring_mode=data.scoring_mode,
    )
    db.add(attempt)
    try:
        await db.commit()
        await db.refresh(attempt)
    except IntegrityError:
        # Lost the race — roll back and fetch the winner's row.
        await db.rollback()
        refetch = await db.execute(
            select(QuizAttempt).where(
                QuizAttempt.user_id == current_user.id,
                QuizAttempt.quiz_id == quiz_id,
                QuizAttempt.submitted.is_(False),
            )
        )
        attempt = refetch.scalar_one()
        questions = await _load_questions_in_order(db, attempt.question_order or question_order)
        return AttemptStartOut(**enrich_attempt(attempt, quiz, current_user), questions=questions)

    await _record_attempt_event(db, attempt.id, "test_started", {"attempt_number": attempt.attempt_number})
    await db.commit()

    await manager.broadcast({
        "type": "quiz_started",
        "user": current_user.username,
        "quiz_id": quiz_id,
        "quiz_title": quiz.title,
        "difficulty": quiz.difficulty.value,
        "subject": quiz.subject,
        "attempt_id": attempt.id,
        "ts": now.isoformat(),
    })
    questions = await _load_questions_in_order(db, attempt.question_order or question_order)
    return AttemptStartOut(**enrich_attempt(attempt, quiz, current_user), questions=questions)


@router.put("/attempts/{attempt_id}/progress", response_model=AttemptOut)
async def save_attempt_progress(
    attempt_id: int,
    data: AttemptProgressUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Persist answers and bookmarks during an attempt.

    Stored state is deliberately server-side so a refresh, reconnect, or a
    second browser session resumes the same in-progress exam.
    """
    result = await db.execute(select(QuizAttempt).where(
        QuizAttempt.id == attempt_id,
        QuizAttempt.user_id == current_user.id,
        QuizAttempt.submitted.is_(False),
    ))
    attempt = result.scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Active attempt not found")
    quiz = (await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))).scalar_one()
    await require_quiz_access(db, current_user.id, quiz)
    if await finalize_if_expired(db, attempt, quiz):
        # The deadline had already passed — the backend just closed this
        # attempt out server-side rather than accepting more answers.
        raise HTTPException(410, {
            "message": "Test duration has expired. Your saved answers were auto-submitted.",
            "attempt_id": attempt.id,
            "status": attempt.status,
        })

    allowed_ids = set(attempt.question_order or [])
    if not allowed_ids:
        allowed_ids = set(await question_bank.list_quiz_question_ids(db, quiz.id))
    if any(question_id not in allowed_ids for question_id in data.answers) or any(question_id not in allowed_ids for question_id in data.bookmarks):
        raise HTTPException(400, "Progress contains a question outside this test")

    attempt.answers = {str(key): value for key, value in data.answers.items()}
    attempt.bookmarks = sorted(set(data.bookmarks)) if quiz.allow_bookmarking else []
    # Merged, not replaced -- a progress save only carries timing for the
    # questions touched since the last save, so overwriting would erase
    # everything recorded earlier in the attempt.
    if data.question_times:
        attempt.question_times = {
            **(attempt.question_times or {}),
            **{str(key): value for key, value in data.question_times.items()},
        }
    await db.commit()
    await db.refresh(attempt)
    return AttemptOut(**enrich_attempt(attempt, quiz, current_user))


@router.post("/attempts/{attempt_id}/events", response_model=AttemptActivityOut, status_code=201)
async def record_attempt_event(
    attempt_id: int,
    data: AttemptActivityCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record a non-invasive client event; no webcam or biometric data."""
    if not data.event_type.strip() or len(data.event_type) > 80:
        raise HTTPException(400, "A valid event type is required")
    attempt = (await db.execute(select(QuizAttempt).where(
        QuizAttempt.id == attempt_id,
        QuizAttempt.user_id == current_user.id,
        QuizAttempt.submitted.is_(False),
    ))).scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Active attempt not found")
    quiz = (await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))).scalar_one()
    await require_quiz_access(db, current_user.id, quiz)
    if await finalize_if_expired(db, attempt, quiz):
        raise HTTPException(410, {
            "message": "Test duration has expired. Your saved answers were auto-submitted.",
            "attempt_id": attempt.id,
            "status": attempt.status,
        })
    event = AttemptActivity(
        attempt_id=attempt.id,
        event_type=data.event_type.strip(),
        metadata_json=data.metadata,
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)
    return AttemptActivityOut(
        id=event.id,
        attempt_id=event.attempt_id,
        event_type=event.event_type,
        metadata=event.metadata_json,
        created_at=event.created_at,
    )


@router.post("/attempts/{attempt_id}/submit", response_model=AttemptResult)
async def submit_quiz(
    attempt_id: int,
    data: SubmitAnswers,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.id == attempt_id,
            QuizAttempt.user_id == current_user.id,
        )
    )
    attempt = result.scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Attempt not found")

    quiz_r = await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))
    quiz = quiz_r.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    await require_quiz_access(db, current_user.id, quiz)
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)

    if attempt.submitted:
        # The backend may have already auto-finalized this attempt (lazy
        # expiry reaper in finalize_if_expired) between the student's last
        # autosave and this submit click landing. Rather than erroring on
        # a click the student has no way to retract, just hand back the
        # already-computed result — same outcome either way.
        percentile = (await compute_quiz_percentiles(db, attempt.quiz_id)).get(attempt.id)
        return AttemptResult(
            **enrich_attempt(attempt, quiz, current_user, percentile),
            answers={str(k): v for k, v in (attempt.answers or {}).items()},
            questions=questions,
            essay_pending=0,
        )

    now = now_ist()
    deadline = attempt_deadline(attempt, quiz)
    late = bool(deadline and now.timestamp() >= deadline)
    # Never merge an answer payload that arrived after the deadline. The
    # attempt is instead finalized from the last server-saved progress.
    # This closes the common "submit after timer" bypass.
    if not late:
        attempt.answers = {str(k): v for k, v in data.answers.items()}
        if data.question_times:
            attempt.question_times = {
                **(attempt.question_times or {}),
                **{str(k): v for k, v in data.question_times.items()},
            }
    finalized_at = deadline if late else now.timestamp()
    status_if_clean = "auto_submitted" if late else "submitted"
    essay_pending = _finalize_attempt(attempt, quiz, questions, status_if_clean, finalized_at)
    attempt.auto_submitted = status_if_clean == "auto_submitted"
    if essay_pending:
        # AI marks the written answers in the background; the student keeps seeing
        # "awaiting grading" until a teacher reviews them.
        from app.services.auto_grading import auto_ai_grade_attempt
        background_tasks.add_task(auto_ai_grade_attempt, attempt.id)
    await _record_attempt_event(
        db,
        attempt.id,
        "test_submitted",
        {"auto": attempt.auto_submitted, "essay_pending": essay_pending},
    )
    await close_active_sessions(db, attempt.id)
    await db.commit()
    await db.refresh(attempt)

    if attempt.status not in ("grading_pending", "ai_graded"):
        # Essay-containing attempts don't have a final score yet -- their
        # result email goes out later, from the admin grading endpoint
        # (see app/routers/admin.py:grade_attempt) once status hits "graded".
        await _maybe_email_result(db, quiz, attempt, current_user.email, current_user.name or current_user.username, background_tasks)

    # Always sent, regardless of the essay/grading-pending gate above or
    # quiz.send_result_email -- this has no score in it, it's purely "we
    # got your submission".
    await _send_submission_ack(db, quiz, current_user.email, current_user.name or current_user.username, background_tasks)

    await manager.broadcast({
        "type": "quiz_submitted",
        "user": current_user.username,
        "quiz_id": attempt.quiz_id,
        "quiz_title": quiz.title if quiz else "",
        "difficulty": quiz.difficulty.value if quiz else "",
        "subject": quiz.subject if quiz else "",
        "attempt_id": attempt.id,
        "score": attempt.score,
        "total": len(questions),
        "ts": now.isoformat(),
    })

    percentile = None
    if attempt.status not in ("grading_pending", "ai_graded"):
        percentile = (await compute_quiz_percentiles(db, attempt.quiz_id)).get(attempt.id)

    return AttemptResult(
        **enrich_attempt(attempt, quiz, current_user, percentile),
        answers={str(k): v for k, v in attempt.answers.items()},
        questions=questions,
        essay_pending=essay_pending,
    )


@router.get("/results", response_model=List[AttemptOut])
async def my_results(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(QuizAttempt)
        .where(QuizAttempt.user_id == current_user.id, QuizAttempt.submitted == True)
        .order_by(QuizAttempt.submitted_at.desc())
    )
    attempts = result.scalars().all()
    # Batch-fetch every quiz these attempts reference in ONE query instead
    # of one SELECT per attempt -- a student with many attempts (including
    # several against the same quiz, via retakes) used to cost one quiz
    # lookup per attempt, not per distinct quiz. This was the other big
    # contributor to a slow student dashboard alongside GET /user/quizzes
    # above.
    quiz_ids = {a.quiz_id for a in attempts}
    quizzes_by_id = {}
    if quiz_ids:
        quiz_rows = (await db.execute(select(Quiz).where(Quiz.id.in_(quiz_ids)))).scalars().all()
        quizzes_by_id = {quiz.id: quiz for quiz in quiz_rows}
    # Cache percentiles per quiz_id within this request -- a student's
    # results list can span many quizzes, but never needs more than one
    # compute_quiz_percentiles() call per distinct quiz.
    percentile_cache: dict[int, dict[int, float]] = {}
    enriched = []
    for attempt in attempts:
        quiz = quizzes_by_id.get(attempt.quiz_id)
        percentile = None
        if attempt.status not in ("grading_pending", "ai_graded"):
            if attempt.quiz_id not in percentile_cache:
                percentile_cache[attempt.quiz_id] = await compute_quiz_percentiles(db, attempt.quiz_id)
            percentile = percentile_cache[attempt.quiz_id].get(attempt.id)
        enriched.append(AttemptOut(**enrich_attempt(attempt, quiz, current_user, percentile)))
    return enriched


@router.get("/results/{attempt_id}", response_model=AttemptResult)
async def result_detail(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.id == attempt_id,
            QuizAttempt.user_id == current_user.id,
            QuizAttempt.submitted == True,
        )
    )
    attempt = result.scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Result not found")

    quiz_r = await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))
    quiz = quiz_r.scalar_one_or_none()
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)

    show_results = bool(quiz.show_results if quiz else True)
    show_answers = bool(quiz.show_answers if quiz else False)
    allow_review = bool(quiz.allow_question_review if quiz else True)
    raw_answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    answers = {str(k): v for k, v in raw_answers.items()} if show_results else {}
    # Only a teacher's saved marks count as reviewed; AI marks stay hidden from the student.
    teacher_grades = {
        k: v for k, v in (attempt.manual_grades or {}).items()
        if (v or {}).get("source", "teacher") == "teacher"
    }
    essay_pending = sum(
        1 for q in questions
        if q.question_type in ("essay", "coding")
        and (attempt.answers or {}).get(str(q.id)) not in (None, "")
        and str(q.id) not in teacher_grades
    )

    # Per-question correctness, computed from the real (never-redacted)
    # question data -- see compute_answer_status()'s docstring. Must happen
    # before the show_answers redaction below, and against `questions`
    # (the live rows), not any redacted copy.
    answer_status = compute_answer_status(questions, raw_answers, manual_grades=teacher_grades) if show_results else {}

    # Build detached response copies instead of mutating the live,
    # session-tracked Question rows below. Question here is the actual
    # SQLAlchemy-mapped object backing the DB row -- setting q.correct_option
    # on it marks that row dirty, and the compute_quiz_percentiles() call
    # further down runs another query on this same session, which triggers
    # SQLAlchemy's autoflush and would permanently write the redacted
    # (None/[]/{}) values back to the questions table. That previously meant
    # viewing a result for a quiz with "Show Correct Answers" off could wipe
    # that question's correct answer for every student, forever.
    questions_out = (
        [QuestionOutWithAnswer.model_validate(q) for q in questions]
        if allow_review and show_results else []
    )
    if not show_answers and show_results:
        for q in questions_out:
            if q.question_type in ("essay", "coding"):
                # The model answer / rubric live in explanation + expected_answers.
                q.explanation = None
                q.expected_answers = []
            if q.question_type in ("multiple_choice", "true_false"):
                q.correct_option = None
            if q.question_type == "multiple_select":
                q.correct_options = []
            if q.question_type == "short_answer":
                q.expected_answers = []
            if q.question_type == "matching":
                q.matching_data = {}

    percentile = None
    if attempt.status not in ("grading_pending", "ai_graded"):
        percentile = (await compute_quiz_percentiles(db, attempt.quiz_id)).get(attempt.id)

    return AttemptResult(
        **enrich_attempt(attempt, quiz, current_user, percentile),
        answers=answers,
        questions=questions_out,
        essay_pending=essay_pending,
        written_grades=teacher_grades if (show_results and attempt.status == "graded") else {},
        answer_status=answer_status,
        show_answers=show_answers,
    )


@router.get("/exams/{slug}/insights", response_model=ExamInsightsOut)
async def exam_insights(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Weak/strong subject & chapter breakdown for the current student,
    across every submitted attempt they've made against `slug` (e.g.
    "neet") -- backs a "My Progress" / "Weak Areas" page. Pure read: all
    the actual analysis lives in app/services/student_insights.py, this
    just loads that exam's subjects + this student's records and hands
    them to analyze().

    Not filtered to the public catalog (unlike GET /exams/{slug}) --
    an organization's own private exam works here too, since the only
    data returned is this student's own attempts, scoped by
    QuizAttempt.user_id inside load_records.
    """
    exam = (await db.execute(
        select(Exam).options(selectinload(Exam.subjects))
        .where(Exam.slug == slug, Exam.is_active.is_(True))
    )).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")

    exam_info = {"slug": exam.slug, "name": exam.name}
    records, attempts_meta = await load_insight_records(db, current_user.id, exam, exam.subjects)
    if not records:
        return ExamInsightsOut(has_data=False, exam=exam_info)

    result = analyze_insights(records, attempts_meta, [s.name for s in exam.subjects])
    return ExamInsightsOut(has_data=True, exam=exam_info, **result)


@router.get("/analysis", response_model=StudentAnalysisOut)
async def student_analysis(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Complete cross-exam student analysis: every submitted attempt across
    every quiz (not scoped to one exam like GET /user/exams/{slug}/insights
    above) -- total tests taken, question-type breakdown, weak/strong
    subjects, and the chapters/topics needing the most improvement. Pure
    numeric/rule-based (see app/services/student_insights.py); never calls
    Gemini, so this always responds fast. The narrative AI write-up on top
    of these same numbers is a separate opt-in call -- see
    POST /analysis/ai-summary below.
    """
    records, attempts_meta, subject_names = await load_all_insight_records(db, current_user.id)
    if not records:
        return StudentAnalysisOut(has_data=False)
    result = analyze_insights(records, attempts_meta, subject_names)
    return StudentAnalysisOut(has_data=True, **result)


@router.post("/analysis/ai-summary", response_model=AiStudySummaryOut)
async def student_analysis_ai_summary(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Recomputes the same numbers as GET /analysis above, then asks Gemini
    for a short narrative write-up on top of them (see
    app/services/study_resources.py) -- kept as its own endpoint, called
    only when the student explicitly asks for it (an "AI Analysis" button
    on the frontend), so the plain numeric page never pays Gemini's
    latency/cost on every visit.
    """
    records, attempts_meta, subject_names = await load_all_insight_records(db, current_user.id)
    if not records:
        raise HTTPException(400, "Take at least one test before requesting an AI analysis")
    result = analyze_insights(records, attempts_meta, subject_names)
    from app.services.study_resources import generate_ai_study_summary
    try:
        summary = await generate_ai_study_summary(result, current_user.name or current_user.username)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    return AiStudySummaryOut(ai_summary=summary)


@router.get("/groups", response_model=List[GroupOut])
async def my_groups(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Groups the current student is a member of, each with its full
    member roster -- backs the student-facing "My Groups" sidebar page.
    Read-only: no join/leave/manage actions live here, those stay under
    the invite-link flow (get_group_invite / join_group_invite below) and
    the admin Groups page."""
    result = await db.execute(
        select(Group)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.student_id == current_user.id)
        .options(
            selectinload(Group.members).selectinload(GroupMember.student),
            selectinload(Group.owner),
        )
        .order_by(Group.name)
    )
    groups = result.scalars().unique().all()
    return [
        GroupOut(
            id=group.id,
            owner_id=group.owner_id,
            name=group.name,
            description=group.description,
            created_at=group.created_at,
            updated_at=group.updated_at,
            member_count=len(group.members),
            members=[
                GroupMemberOut(
                    student_id=gm.student.id,
                    username=gm.student.username,
                    name=gm.student.name,
                    email=gm.student.email,
                )
                for gm in group.members if gm.student
            ],
            owner_name=group.owner.name if group.owner else None,
            chat_enabled=bool(group.chat_enabled),
        )
        for group in groups
    ]


@router.get("/groups/invite/{invite_token}", response_model=GroupInviteOut)
async def get_group_invite(
    invite_token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student), selectinload(Group.owner))
        .where(Group.invite_token == invite_token)
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(404, "Invite not found")
    if not group.invitation_enabled:
        raise HTTPException(403, "This group invitation is disabled")
    if group.invitation_expires_at and now_ist().replace(tzinfo=None) > group.invitation_expires_at:
        raise HTTPException(410, "This group invitation has expired")
    if group.invitation_max_uses is not None and group.invitation_use_count >= group.invitation_max_uses:
        raise HTTPException(410, "This group invitation has reached its usage limit")
    return GroupInviteOut(
        group_id=group.id,
        group_name=group.name,
        description=group.description,
        owner_name=group.owner.name if group.owner else None,
        invite_token=group.invite_token or "",
        member_count=len(group.members),
        invitation_enabled=group.invitation_enabled,
        invitation_expires_at=group.invitation_expires_at,
        invitation_max_uses=group.invitation_max_uses,
        invitation_use_count=group.invitation_use_count,
        uses_remaining=(max(0, group.invitation_max_uses - group.invitation_use_count) if group.invitation_max_uses is not None else None),
    )


@router.post("/groups/invite/join", response_model=GroupOut)
async def join_group_invite(
    data: GroupInviteJoinRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student))
        .where(Group.invite_token == data.invite_token)
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(404, "Invite not found")
    if not group.invitation_enabled:
        raise HTTPException(403, "This group invitation is disabled")
    if group.invitation_expires_at and now_ist().replace(tzinfo=None) > group.invitation_expires_at:
        raise HTTPException(410, "This group invitation has expired")

    existing = (await db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.student_id == current_user.id)
    )).scalar_one_or_none()
    if not existing:
        # Check the usage cap only for genuinely new joins — someone who's
        # already a member (e.g. re-opening the same invite link) should
        # never be blocked by a limit that's about to be hit by others.
        if group.invitation_max_uses is not None and group.invitation_use_count >= group.invitation_max_uses:
            raise HTTPException(410, "This group invitation has reached its usage limit")
        db.add(GroupMember(group_id=group.id, student_id=current_user.id))
        group.invitation_use_count += 1
        await db.commit()

    result = await db.execute(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student))
        .where(Group.id == group.id)
    )
    group = result.scalar_one()
    return GroupOut(
        id=group.id,
        owner_id=group.owner_id,
        name=group.name,
        description=group.description,
        created_at=group.created_at,
        updated_at=group.updated_at,
        member_count=len(group.members),
        members=[
            {
                "student_id": gm.student.id,
                "username": gm.student.username,
                "name": gm.student.name,
                "email": gm.student.email,
            }
            for gm in group.members if gm.student
        ],
    )


# ── Open (self-join) groups ─────────────────────────────────────────────────────────────────
# An admin marks a group open (Group.is_open, e.g. "NEET2026"); it is then
# listed to EVERY signed-in student -- including self-registered accounts
# with no organization -- who can join or leave it themselves. Membership is
# an ordinary GroupMember row, so any quiz assigned to the group becomes
# available through the normal rules in app/services/quiz_access.py.
# Deliberately under /groups/open/... so these never collide with the
# invite routes above (/groups/invite/...).

async def _open_group_out(db: AsyncSession, group: Group, user_id: int) -> OpenGroupOut:
    member_count = (await db.execute(
        select(func.count(GroupMember.student_id)).where(GroupMember.group_id == group.id)
    )).scalar() or 0
    is_member = (await db.execute(
        select(GroupMember.group_id).where(GroupMember.group_id == group.id, GroupMember.student_id == user_id)
    )).first() is not None
    org_name = None
    if group.organization_id:
        org_name = (await db.execute(
            select(Organization.name).where(Organization.id == group.organization_id)
        )).scalar_one_or_none()
    return OpenGroupOut(
        id=group.id,
        name=group.name,
        description=group.description,
        owner_name=group.owner.name if group.owner else None,
        organization_name=org_name,
        member_count=member_count,
        is_member=is_member,
        created_at=group.created_at,
    )


async def _get_open_group_or_404(db: AsyncSession, group_id: int) -> Group:
    group = (await db.execute(
        select(Group).options(selectinload(Group.owner)).where(Group.id == group_id)
    )).scalar_one_or_none()
    if not group or not group.is_open:
        raise HTTPException(404, "Open group not found")
    return group


@router.get("/groups/open", response_model=List[OpenGroupOut])
async def list_open_groups(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every open group on the platform, newest-name first, flagged with
    whether the caller has already joined it. Not scoped to the caller's
    organization -- open groups exist precisely so people with no
    organization (self-registered accounts) have something to join."""
    groups = (await db.execute(
        select(Group).options(selectinload(Group.owner)).where(Group.is_open.is_(True)).order_by(Group.name)
    )).scalars().all()
    if not groups:
        return []
    group_ids = [g.id for g in groups]
    counts = {
        gid: n for gid, n in (await db.execute(
            select(GroupMember.group_id, func.count(GroupMember.student_id))
            .where(GroupMember.group_id.in_(group_ids))
            .group_by(GroupMember.group_id)
        )).all()
    }
    mine = set((await db.execute(
        select(GroupMember.group_id).where(
            GroupMember.student_id == current_user.id, GroupMember.group_id.in_(group_ids)
        )
    )).scalars().all())
    org_ids = {g.organization_id for g in groups if g.organization_id}
    org_names: dict[int, str] = {}
    if org_ids:
        org_names = {
            oid: name for oid, name in (await db.execute(
                select(Organization.id, Organization.name).where(Organization.id.in_(org_ids))
            )).all()
        }
    return [
        OpenGroupOut(
            id=g.id,
            name=g.name,
            description=g.description,
            owner_name=g.owner.name if g.owner else None,
            organization_name=org_names.get(g.organization_id) if g.organization_id else None,
            member_count=counts.get(g.id, 0),
            is_member=g.id in mine,
            created_at=g.created_at,
        )
        for g in groups
    ]


@router.post("/groups/open/{group_id}/join", response_model=OpenGroupOut)
async def join_open_group(
    group_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Self-join an open group. Idempotent: joining a group you're already
    in just returns it. 404s for a group that isn't open (or doesn't
    exist) so closed groups can't be probed by id."""
    if current_user.is_admin:
        raise HTTPException(403, "Admin accounts can't join groups as a student")
    group = await _get_open_group_or_404(db, group_id)
    existing = (await db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.student_id == current_user.id)
    )).scalar_one_or_none()
    if not existing:
        db.add(GroupMember(group_id=group.id, student_id=current_user.id))
        try:
            await db.commit()
        except IntegrityError:
            # A double-click / second tab raced us to the same insert --
            # the caller is a member either way.
            await db.rollback()
    return await _open_group_out(db, group, current_user.id)


@router.post("/groups/open/{group_id}/leave", response_model=OpenGroupOut)
async def leave_open_group(
    group_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Leave a group you joined yourself. Only for open groups -- membership
    in a closed group is managed by its owner, not the student."""
    group = await _get_open_group_or_404(db, group_id)
    member = (await db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.student_id == current_user.id)
    )).scalar_one_or_none()
    if member:
        await db.delete(member)
        await db.commit()
    return await _open_group_out(db, group, current_user.id)
