from datetime import timedelta
from zoneinfo import ZoneInfo
from datetime import datetime as dt

import logging
import os

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Header, UploadFile
from fastapi.concurrency import run_in_threadpool
from jose import jwt, JWTError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.quiz import Quiz, Question, QuizAttempt, Group, GroupMember
from app.models.quiz import AttemptActivity
from app.models.user import User
from app.models.organization import Organization
from app.schemas.quiz import (
    QuizDetail,
    PublicStartRequest,
    PublicAttemptOut,
    SubmitAnswers,
    AttemptResult,
    AttemptStartOut,
    AttemptActivityCreate,
    AttemptActivityOut,
    QuestionOutWithAnswer,
    GroupInviteOut,
)
from app.schemas.user import UserCreate, Token, UserOut
from app.core.security import SECRET_KEY, ALGORITHM, create_access_token, hash_password
from app.core import email_client
from app.services import org_email
from app.services import email_templates
from app.services.question_types import score_attempt, compute_answer_status
from app.services import question_bank
from app.models.proctoring import ProctoringSession, ProctoringEvent
from app.schemas.proctoring import (
    PublicProctoringSessionStart,
    ProctoringSessionOut,
    ProctoringEventCreate,
    ProctoringEventOut,
)
from app.services.risk_score import decay_score, risk_level, weight_for
from app.services.proctoring_ingest import (
    UnsupportedEvent,
    ingest_browser_event,
    ingest_camera_frame,
    resolve_session_proctoring_config,
)
from app.services.frame_detection import DetectorUnavailable
from app.schemas.proctoring import FrameAnalysisOut
from app.services import face_service
from app.schemas.face import GuestFaceEnrollOut
from app.ai.face.arcface_service import DetectorUnavailable as FaceDetectorUnavailable, FaceQualityError

MAX_FACE_IMAGE_BYTES = int(os.getenv("FACE_IMAGE_MAX_BYTES", str(4 * 1024 * 1024)))

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/public", tags=["Public"])


def _safe_send_result_email(**kwargs):
    """Sync wrapper run by BackgroundTasks (which threadpools a plain sync
    callable automatically) -- see the identical helper + explanation in
    app/routers/user.py. This is what actually makes the email
    fire-and-forget: previously _maybe_email_result awaited
    run_in_threadpool(...) directly inside the request, so a guest's submit
    click sat there for however long the SMTP connect+login+send took
    (each smtplib call has a 15s socket timeout -- see
    app/core/email_client.py) before the response could return. Sends
    pre-rendered content -- see _maybe_email_result below, which resolves
    the org's own "result" template via app/services/email_templates.py
    before queuing this, since template lookup needs the async db session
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


async def _maybe_email_result(db: AsyncSession, quiz: Quiz, attempt: QuizAttempt, background_tasks: BackgroundTasks):
    """Queues the guest's result email to send AFTER the response is
    returned (see _safe_send_result_email above), keyed off the guest's
    email instead of a user account. Sends via the quiz's own
    organization's SMTP settings if configured (see
    app/services/org_email.py), falling back to the platform-wide .env
    config otherwise. Content comes from the org's own customized "result"
    template if they've set one (see app/services/email_templates.py),
    otherwise the built-in default -- except when the admin has turned
    show_results off for this quiz, which always uses a fixed minimal
    confirmation instead (see the identical carve-out + rationale in
    app/routers/user.py's _maybe_email_result)."""
    if not quiz or not quiz.send_result_email or not attempt.guest_email:
        return
    smtp_config = await org_email.get_org_smtp_config(db, quiz.organization_id)
    if not email_client.is_configured(smtp_config):
        logger.warning("send_result_email is on for quiz %s but SMTP is not configured", quiz.id)
        return
    to_name = attempt.guest_name or ""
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
        to_email=attempt.guest_email, subject=subject, text_body=text_body, html_body=html_body,
        smtp_config=smtp_config,
    )


async def _send_submission_ack(db: AsyncSession, quiz: Quiz | None, attempt: QuizAttempt, background_tasks: BackgroundTasks):
    """Guest counterpart of the same helper in app/routers/user.py --
    always queued regardless of quiz.send_result_email (that toggle only
    controls whether a *score* gets emailed; this has no score in it).
    Especially useful for guests since email is the only place they can
    look back at afterward -- there's no login/results list otherwise.
    Content comes from the org's own customized "submission_ack" template
    if they've set one (see app/services/email_templates.py), otherwise
    the built-in default.
    """
    if not attempt.guest_email:
        return
    smtp_config = await org_email.get_org_smtp_config(db, quiz.organization_id if quiz else None)
    if not email_client.is_configured(smtp_config):
        logger.warning("Could not send submission acknowledgement for guest attempt %s -- SMTP is not configured", attempt.id)
        return
    subject, text_body, html_body = await email_templates.render_template(
        db, quiz.organization_id if quiz else None, "submission_ack",
        {"to_name": attempt.guest_name or "there", "quiz_title": quiz.title if quiz else "your test"},
    )
    background_tasks.add_task(
        _safe_send_submission_ack,
        to_email=attempt.guest_email, subject=subject, text_body=text_body, html_body=html_body,
        smtp_config=smtp_config,
    )

IST = ZoneInfo("Asia/Kolkata")
ATTEMPT_TOKEN_EXPIRE = timedelta(hours=6)
# Same clock-drift allowance as the authenticated flow (see
# app/routers/user.py:START_GRACE) — the guest name/email gate lets a
# guest sit through the fullscreen permission check and a live countdown
# before /start is actually called, so this only ever absorbs drift
# between the guest's browser clock and the server's.
START_GRACE = timedelta(seconds=5)


def now_ist():
    return dt.now(IST)


def normalize_ist(when):
    """Quiz.scheduled_start/scheduled_end and QuizAttempt.started_at are
    all stored as naive datetimes that are already IST wall-clock time
    (see now_ist/to_naive) — this just reattaches the tzinfo so they can
    be compared against/subtracted from an aware now_ist() value."""
    if when is None:
        return None
    return when.replace(tzinfo=IST) if when.tzinfo is None else when.astimezone(IST)


def to_naive(when):
    if when is None:
        return None
    return when.replace(tzinfo=None)


def make_attempt_token(attempt_id: int) -> str:
    return create_access_token(
        {"attempt_id": attempt_id, "type": "public_attempt"},
        expires_delta=ATTEMPT_TOKEN_EXPIRE,
    )


async def _record_attempt_event(db: AsyncSession, attempt_id: int, event_type: str, metadata: dict | None = None):
    db.add(AttemptActivity(attempt_id=attempt_id, event_type=event_type, metadata_json=metadata or {}))


def attempt_deadline(attempt: QuizAttempt, quiz: Quiz | None):
    """Same duration-timer contract as the authenticated flow (see
    app/routers/user.py) — guests get the same backend-authoritative
    deadline instead of an honor-system timer. Returns a unix timestamp,
    or None if the quiz has no duration limit."""
    if not quiz or not quiz.duration_minutes:
        return None
    return normalize_ist(attempt.started_at).timestamp() + quiz.duration_minutes * 60


async def get_public_quiz(slug: str, db: AsyncSession) -> Quiz:
    result = await db.execute(
        select(Quiz).where(Quiz.public_slug == slug, Quiz.is_public.is_(True))
    )
    quiz = result.scalar_one_or_none()
    if not quiz or not quiz.is_active:
        raise HTTPException(404, "This link is invalid or no longer active")
    # Same asymmetry as the authenticated flow's get_quiz (see
    # app/routers/user.py): viewing/instructions only blocks once the
    # window has ended; "not open yet" is only enforced at actual start,
    # in start_public_attempt below, so a guest can still see quiz info
    # (title, instructions, question count) ahead of the scheduled start.
    end = normalize_ist(quiz.scheduled_end)
    if end and now_ist() > end:
        raise HTTPException(403, "This quiz's scheduled window has ended")
    return quiz


async def guest_attempt_stats(db: AsyncSession, quiz: Quiz, email: str):
    """Same completed-attempt cap as the authenticated flow (see
    app/routers/user.py:attempt_stats), keyed by guest email instead of a
    user id — guests never get an account, so email (now required on every
    public start request) is the only stable identity we have to tie
    retakes/max_attempts to. Matched case-insensitively."""
    completed = (await db.execute(
        select(func.count(QuizAttempt.id)).where(
            QuizAttempt.quiz_id == quiz.id,
            QuizAttempt.submitted.is_(True),
            func.lower(QuizAttempt.guest_email) == email.lower(),
        )
    )).scalar() or 0
    effective_max = quiz.max_attempts if quiz.allow_retakes else 1
    remaining = max(0, effective_max - completed)
    return completed, effective_max, remaining


async def get_attempt_from_token(
    attempt_id: int,
    authorization: str = Header(None),
    db: AsyncSession = Depends(get_db),
) -> QuizAttempt:
    """Validates the short-lived signed token handed back by /start, in
    place of a login — guests never get a real account/JWT."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing attempt token")
    token = authorization.split(" ", 1)[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "public_attempt" or int(payload.get("attempt_id", -1)) != attempt_id:
            raise HTTPException(401, "Invalid attempt token")
    except (JWTError, ValueError, TypeError):
        raise HTTPException(401, "Invalid or expired attempt token")

    result = await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.id == attempt_id,
            QuizAttempt.user_id.is_(None),
        )
    )
    attempt = result.scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Attempt not found")
    return attempt


# ─────────────────────────────────────────────────────────────────────────
# Group invite — unauthenticated view + self-register-and-join
#
# Mirrors GET /user/groups/invite/{token} and POST /user/groups/invite/join
# (app/routers/user.py), but for someone with no account at all. Anticipated
# in User.organization_id's docstring (app/models/user.py): "a freshly
# self-registered student has no org until an admin/manager brings them
# into one (e.g. via a group invite tied to an org)" -- this is that path.
# The authenticated routes are untouched; an already-logged-in person still
# uses those to join.
# ─────────────────────────────────────────────────────────────────────────

def _valid_invite_or_error(group: Group | None) -> Group:
    if not group:
        raise HTTPException(404, "Invite not found")
    if not group.invitation_enabled:
        raise HTTPException(403, "This group invitation is disabled")
    if group.invitation_expires_at and now_ist().replace(tzinfo=None) > group.invitation_expires_at:
        raise HTTPException(410, "This group invitation has expired")
    if group.invitation_max_uses is not None and group.invitation_use_count >= group.invitation_max_uses:
        raise HTTPException(410, "This group invitation has reached its usage limit")
    return group


@router.get("/groups/invite/{invite_token}", response_model=GroupInviteOut)
async def get_public_group_invite(invite_token: str, db: AsyncSession = Depends(get_db)):
    """No-login view of an invite -- lets someone without an account see
    what they're being invited to (group name, who shared it, member
    count) before deciding to register. Same GroupInviteOut shape already
    returned to logged-in viewers; carries nothing sensitive beyond what
    holding the link itself already implies.
    """
    result = await db.execute(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student), selectinload(Group.owner))
        .where(Group.invite_token == invite_token)
    )
    group = _valid_invite_or_error(result.scalar_one_or_none())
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


@router.post("/groups/invite/{invite_token}/register", response_model=Token, status_code=201)
async def register_and_join_group_invite(
    invite_token: str,
    data: UserCreate,
    db: AsyncSession = Depends(get_db),
):
    """Turns a group invite link directly into a brand-new account plus
    group membership, in one step -- no login required beforehand. The new
    account's organization_id comes from the group's own (denormalized)
    organization_id, falling back to the group owner's organization_id for
    any older group row created before that column existed. Returns a
    Token (not just UserOut, unlike POST /auth/register) so the frontend
    can log the person straight in instead of bouncing them to /login.
    """
    result = await db.execute(
        select(Group).options(selectinload(Group.members)).where(Group.invite_token == invite_token)
    )
    group = _valid_invite_or_error(result.scalar_one_or_none())

    if not data.name.strip():
        raise HTTPException(400, "Name is required")
    existing = await db.execute(select(User).where(
        (User.username == data.username) | (User.email == data.email)
    ))
    if existing.scalar_one_or_none():
        raise HTTPException(400, "Username or email already exists -- log in instead, then use the invite link again")

    org_id = group.organization_id
    if org_id is None:
        owner = await db.get(User, group.owner_id)
        org_id = owner.organization_id if owner else None

    user = User(
        name=data.name.strip(),
        username=data.username,
        email=data.email,
        hashed_password=hash_password(data.password),
        organization_id=org_id,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(400, "Username or email already exists -- log in instead, then use the invite link again")

    db.add(GroupMember(group_id=group.id, student_id=user.id))
    group.invitation_use_count += 1
    await db.commit()
    await db.refresh(user)

    org = await db.get(Organization, user.organization_id) if user.organization_id else None
    token = create_access_token({"sub": str(user.id)})
    return Token(
        access_token=token,
        token_type="bearer",
        user=UserOut.model_validate({
            **{column.name: getattr(user, column.name) for column in User.__table__.columns},
            "organization_logo_url": org.logo_url if org else None,
        }),
    )


@router.get("/quizzes/{slug}", response_model=QuizDetail)
async def get_public_quiz_detail(slug: str, db: AsyncSession = Depends(get_db)):
    quiz = await get_public_quiz(slug, db)
    questions = await question_bank.list_quiz_questions(db, quiz.id)
    # Camera-based frame signals (multi_face/object_detection/face_identity)
    # now run for guests too -- ProctoringSession.user_id is nullable
    # specifically for this (see app/models/proctoring.py), and
    # ingest_camera_frame()'s face_identity check now resolves a guest's
    # identity via (quiz_id, guest_email) instead of a user id (see
    # _check_face_identity / _resolve_guest_identity in
    # app/services/proctoring_ingest.py) once the guest has enrolled a
    # reference photo through POST /quizzes/{slug}/face/enroll below. So
    # guest_proctoring now just follows the admin's configured
    # quiz.proctoring as-is instead of forcing face_identity off.
    guest_proctoring = quiz.proctoring
    # Built explicitly (not QuizDetail.model_validate(quiz)) because that
    # touches the lazy `Quiz.questions` relationship outside an await
    # context and blows up with MissingGreenlet under async SQLAlchemy.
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
        question_count=len(questions),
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
        proctoring=guest_proctoring,
        device_restriction=quiz.device_restriction,
        questions=[],
    )


@router.post("/quizzes/{slug}/face/enroll", response_model=GuestFaceEnrollOut)
async def enroll_guest_face(
    slug: str,
    email: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Guest counterpart of POST /proctoring/face/enroll -- captured at the
    gate (see the QuizPermissions step in PublicTakeQuiz.jsx), before any
    attempt/attempt-token exists, so it's authenticated by nothing more
    than the public quiz slug + the email the guest is about to start
    with, and keyed by (quiz.id, email) via face_service.build_guest_key.
    Only meaningful once the quiz's proctoring config actually has
    face_identity on (see guest_proctoring in get_public_quiz_detail below)
    -- the frontend doesn't call this otherwise. Re-enrolling (same quiz +
    email) overwrites the previous embedding, same upsert behavior as the
    authenticated /proctoring/face/enroll route.
    """
    quiz = await get_public_quiz(slug, db)
    email = email.strip()
    if not email:
        raise HTTPException(400, "Email is required")
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(400, "Image must be JPEG, PNG, or WEBP")
    raw = await file.read()
    if not raw or len(raw) > MAX_FACE_IMAGE_BYTES:
        raise HTTPException(413, "Image is empty or too large")
    try:
        embedding, quality = await run_in_threadpool(face_service.extract_embedding, raw)
    except FaceDetectorUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except FaceQualityError as exc:
        raise HTTPException(400, str(exc)) from exc
    return await face_service.enroll_guest(db, quiz.id, email, embedding, quality)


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
        import random
        ids = random.sample(ids, quiz.random_question_count)
    if quiz.randomize_questions:
        import random
        random.shuffle(ids)
    return ids


@router.post("/quizzes/{slug}/start", response_model=AttemptStartOut, status_code=201)
async def start_public_attempt(
    slug: str,
    data: PublicStartRequest,
    db: AsyncSession = Depends(get_db),
):
    quiz = await get_public_quiz(slug, db)
    if not data.name.strip():
        raise HTTPException(400, "Name is required")

    # Same scheduled-window enforcement as the authenticated start_quiz
    # (see app/routers/user.py) — a public link doesn't bypass the quiz's
    # own schedule, only the login requirement.
    now = now_ist()
    start = normalize_ist(quiz.scheduled_start)
    end = normalize_ist(quiz.scheduled_end)
    if start and now < start - START_GRACE:
        raise HTTPException(403, {"message": "Quiz not started yet", "start_time": start.isoformat()})
    if end and now > end:
        raise HTTPException(403, "Quiz time has ended")

    # Same completed-attempt cap as the authenticated flow, keyed by the
    # (now-required) guest email — see guest_attempt_stats above.
    completed, effective_max, remaining = await guest_attempt_stats(db, quiz, data.email)
    if completed and not quiz.allow_retakes:
        raise HTTPException(403, "Retakes are not allowed for this test")
    if remaining <= 0:
        raise HTTPException(403, "Maximum attempts reached")

    question_order = await _select_random_question_ids(db, quiz)
    if not question_order:
        raise HTTPException(400, "This quiz has no questions yet")

    # Guests still get a fresh attempt row on every visit (no session to
    # resume an in-progress one against, unlike the authenticated flow) —
    # but it's no longer unlimited: the cap above stops a new one once
    # they've used up their allotted (submitted) attempts for this email.
    attempt = QuizAttempt(
        user_id=None,
        guest_name=data.name.strip(),
        guest_email=data.email,
        quiz_id=quiz.id,
        answers={},
        score=0,
        total=0,
        submitted=False,
        started_at=to_naive(now_ist()),
        status="in_progress",
        attempt_number=completed + 1,
        question_order=question_order,
        bookmarks=[],
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)
    await _record_attempt_event(db, attempt.id, "test_started", {"guest": True})
    await db.commit()

    questions = await _load_questions_in_order(db, question_order)
    return AttemptStartOut(
        id=attempt.id,
        quiz_id=attempt.quiz_id,
        user_id=None,
        score=attempt.score,
        total=attempt.total,
        submitted=attempt.submitted,
        started_at=attempt.started_at,
        submitted_at=attempt.submitted_at,
        guest_name=attempt.guest_name,
        guest_email=attempt.guest_email,
        status=attempt.status,
        percentage=attempt.percentage,
        total_points=attempt.total_points,
        time_spent_seconds=attempt.time_spent_seconds,
        attempt_number=attempt.attempt_number,
        passed=attempt.passed,
        auto_submitted=attempt.auto_submitted,
        question_order=attempt.question_order or [],
        bookmarks=attempt.bookmarks or [],
        attempt_token=make_attempt_token(attempt.id),
        questions=questions,
    )


@router.post("/attempts/{attempt_id}/submit", response_model=AttemptResult)
async def submit_public_attempt(
    attempt_id: int,
    data: SubmitAnswers,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    if attempt.submitted:
        raise HTTPException(400, "Already submitted")

    quiz_r = await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))
    quiz = quiz_r.scalar_one_or_none()
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)

    now = now_ist()

    # Backend-authoritative timer, same contract as the authenticated flow:
    # if the deadline already passed by the time this submit lands, mark it
    # auto_submitted instead of a normal on-time submission. This is a
    # belt-and-suspenders check alongside the background expiry reaper in
    # main.py, which also finalizes guest attempts (it queries all
    # unsubmitted QuizAttempts, not just logged-in users').
    deadline = attempt_deadline(attempt, quiz)
    late = bool(deadline and now.timestamp() >= deadline)

    # A request arriving after the server deadline must not add its payload
    # to the attempt. Grade only the answers persisted before time elapsed.
    if not late:
        attempt.answers = {str(k): v for k, v in data.answers.items()}
        if data.question_times:
            attempt.question_times = {
                **(attempt.question_times or {}),
                **{str(k): v for k, v in data.question_times.items()},
            }
    summary = score_attempt(questions, {int(k): v for k, v in (attempt.answers or {}).items()})
    attempt.score = summary["correct_answers"]
    attempt.total = summary["gradable_questions"]
    attempt.max_points = summary["max_points"]
    attempt.obtained_points = summary["earned_points"]
    attempt.total_points = summary["max_points"]
    attempt.percentage = round((summary["earned_points"] / summary["max_points"] * 100) if summary["max_points"] else 0, 2)
    attempt.passed = attempt.percentage >= (quiz.passing_percentage if quiz else 0)
    attempt.time_spent_seconds = max(
        0, int((deadline if late else now.timestamp()) - normalize_ist(attempt.started_at).timestamp())
    )
    attempt.status = "auto_submitted" if late else "submitted"
    attempt.auto_submitted = late
    attempt.submitted = True
    attempt.submitted_at = to_naive(dt.fromtimestamp(deadline, IST) if late else now)
    attempt.correct_answers = summary["correct_answers"]
    attempt.incorrect_answers = summary["incorrect_answers"]
    attempt.partial_answers = summary["partial_answers"]
    attempt.unanswered_questions = summary["unanswered_questions"]
    await _record_attempt_event(db, attempt.id, "test_submitted", {"auto": False, "guest": True})
    await db.commit()
    await db.refresh(attempt)

    await _maybe_email_result(db, quiz, attempt, background_tasks)

    # Always sent, regardless of quiz.send_result_email -- this has no
    # score in it, it's purely "we got your submission".
    await _send_submission_ack(db, quiz, attempt, background_tasks)

    # Same show_results / show_answers / allow_question_review gating as
    # the authenticated flow's GET /user/results/{id} (see
    # app/routers/user.py:result_detail) — previously this endpoint just
    # always returned the full answer key regardless of the quiz's own
    # settings, so a guest could see correct answers (or a score at all)
    # even when the admin had explicitly turned those off. Unlike the
    # authenticated flow, a guest's submit response IS what's displayed
    # (there's no separate gated re-fetch), so the gating has to live here.
    show_results = bool(quiz.show_results if quiz else True)
    show_answers = bool(quiz.show_answers if quiz else False)
    allow_review = bool(quiz.allow_question_review if quiz else True)
    raw_answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    answers_out = {str(k): v for k, v in raw_answers.items()} if show_results else {}
    answer_status = compute_answer_status(questions, raw_answers) if show_results else {}
    # Detached copies -- never mutate the live Question rows (see the same
    # note in app/routers/user.py:result_detail).
    questions_out = (
        [QuestionOutWithAnswer.model_validate(q) for q in questions]
        if (allow_review and show_results) else []
    )
    if not show_answers and show_results:
        for q in questions_out:
            if q.question_type in ("multiple_choice", "true_false"):
                q.correct_option = None
            if q.question_type == "multiple_select":
                q.correct_options = []
            if q.question_type == "short_answer":
                q.expected_answers = []
            if q.question_type == "matching":
                q.matching_data = {}

    return AttemptResult(
        id=attempt.id, quiz_id=attempt.quiz_id, user_id=None,
        score=attempt.score if show_results else 0,
        total=attempt.total, submitted=attempt.submitted,
        started_at=attempt.started_at, submitted_at=attempt.submitted_at,
        quiz_title=quiz.title if quiz else None,
        difficulty=quiz.difficulty.value if quiz else None,
        guest_name=attempt.guest_name, guest_email=attempt.guest_email,
        status=attempt.status, percentage=attempt.percentage if show_results else 0,
        total_points=attempt.total_points, time_spent_seconds=attempt.time_spent_seconds,
        attempt_number=attempt.attempt_number, passed=attempt.passed if show_results else None,
        auto_submitted=attempt.auto_submitted,
        question_order=attempt.question_order or [], bookmarks=attempt.bookmarks or [],
        question_times=attempt.question_times or {},
        answers=answers_out,
        questions=questions_out,
        essay_pending=summary["essay_pending"],
        answer_status=answer_status,
        show_answers=show_answers,
    )


@router.post("/attempts/{attempt_id}/events", response_model=AttemptActivityOut, status_code=201)
async def record_public_attempt_event(
    attempt_id: int,
    data: AttemptActivityCreate,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    """Proctoring event log for guest attempts — tab switches, fullscreen
    exits, answer changes, etc. Mirrors POST /user/attempts/{id}/events;
    the only difference is auth (attempt token instead of a user JWT), same
    as every other public route in this file."""
    if not data.event_type.strip() or len(data.event_type) > 80:
        raise HTTPException(400, "A valid event type is required")
    if attempt.submitted:
        raise HTTPException(400, "Attempt already submitted")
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


# ─────────────────────────────────────────────────────────────────────────
# Guest proctoring session (tab-switch/fullscreen risk scoring, camera on
# when the admin's quiz.proctoring config enables it)
#
# Guest counterpart of the /proctoring/sessions/* routes in
# app/routers/proctoring.py -- same ProctoringSession row, same
# ingest_browser_event/ingest_camera_frame pipeline, just scoped by this
# attempt's own signed attempt-token (get_attempt_from_token, above)
# instead of a user JWT, since guests have no User row.
# ProctoringSession.user_id is nullable for exactly this case (see
# app/models/proctoring.py). face_identity now works for guests too, once
# they've enrolled a reference photo via POST /quizzes/{slug}/face/enroll
# above (see _resolve_guest_identity in app/services/proctoring_ingest.py)
# -- it follows the quiz's own configured proctoring toggle, same as the
# multi_face/object_detection frame signals below and the authenticated
# flow.
# ─────────────────────────────────────────────────────────────────────────

def _public_session_out(item: ProctoringSession) -> ProctoringSessionOut:
    return ProctoringSessionOut(
        id=item.id, attempt_id=item.attempt_id, user_id=item.user_id,
        consented=item.consented, status=item.status,
        current_risk_score=item.current_risk_score, risk_level=item.risk_level,
        started_at=item.started_at, ended_at=item.ended_at,
    )


def _public_event_out(item: ProctoringEvent) -> ProctoringEventOut:
    return ProctoringEventOut(
        id=item.id, session_id=item.session_id, event_type=item.event_type,
        confidence=item.confidence, severity=item.severity,
        started_at=item.started_at, ended_at=item.ended_at,
        duration_seconds=item.duration_seconds, occurrence_count=item.occurrence_count,
        confirmed=item.confirmed, metadata=item.metadata_json or {},
        risk_weight=weight_for(item.event_type),
    )


async def _own_public_proctoring_session(attempt: QuizAttempt, db: AsyncSession) -> ProctoringSession:
    item = (await db.execute(
        select(ProctoringSession).where(ProctoringSession.attempt_id == attempt.id)
    )).scalar_one_or_none()
    if not item:
        raise HTTPException(404, "Proctoring session not found")
    return item


@router.post("/attempts/{attempt_id}/proctoring/start", response_model=ProctoringSessionOut, status_code=201)
async def start_public_proctoring_session(
    attempt_id: int,
    data: PublicProctoringSessionStart,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    if not data.consent:
        raise HTTPException(400, "Explicit consent is required to enable activity monitoring")
    if attempt.submitted:
        raise HTTPException(404, "Active attempt not found")
    existing = (await db.execute(
        select(ProctoringSession).where(ProctoringSession.attempt_id == attempt.id)
    )).scalar_one_or_none()
    if existing:
        return _public_session_out(existing)
    item = ProctoringSession(attempt_id=attempt.id, user_id=None, consented=True)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return _public_session_out(item)


@router.post("/attempts/{attempt_id}/proctoring/events", response_model=ProctoringEventOut, status_code=201)
async def record_public_proctoring_event(
    attempt_id: int,
    data: ProctoringEventCreate,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    session = await _own_public_proctoring_session(attempt, db)
    if session.status != "active":
        raise HTTPException(409, "Proctoring session is not active")
    if attempt.submitted:
        raise HTTPException(409, "The exam attempt has ended")
    try:
        item = await ingest_browser_event(db, session, data.event_type, data.metadata)
    except UnsupportedEvent as exc:
        raise HTTPException(400, str(exc)) from exc
    return _public_event_out(item)


@router.post("/attempts/{attempt_id}/proctoring/frames", response_model=FrameAnalysisOut)
async def analyze_public_proctoring_frame(
    attempt_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    """Guest counterpart of POST /proctoring/sessions/{id}/frames -- same
    ingest_camera_frame pipeline, just authenticated by the attempt token
    instead of a user JWT (see get_attempt_from_token above). Only reached
    at all when the quiz's proctoring config has `camera` on (see
    quiz.proctoring / guest_proctoring in get_public_quiz_detail) --
    PublicTakeQuiz.jsx doesn't start sending frames otherwise. Routine
    frames are analyzed in memory and discarded, same as the authenticated
    route; only frames behind a newly-confirmed medium/high event are
    written to evidence.
    """
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(400, "Frame must be JPEG, PNG, or WEBP")
    raw = await file.read()
    if not raw or len(raw) > int(os.getenv("PROCTORING_MAX_FRAME_BYTES", str(2 * 1024 * 1024))):
        raise HTTPException(413, "Frame is empty or too large")
    session = await _own_public_proctoring_session(attempt, db)
    if session.status != "active" or attempt.submitted:
        raise HTTPException(409, "The exam attempt has ended")
    try:
        result = await ingest_camera_frame(db, session, raw)
    except DetectorUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return FrameAnalysisOut(**result["analysis"], confirmed_events=result["confirmed_events"])


@router.post("/attempts/{attempt_id}/proctoring/end", response_model=ProctoringSessionOut)
async def end_public_proctoring_session(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    item = await _own_public_proctoring_session(attempt, db)
    if item.status == "active":
        config = await resolve_session_proctoring_config(db, item)
        now = now_ist()
        item.current_risk_score = round(decay_score(item.current_risk_score or 0, item.last_score_at, now), 2)
        item.risk_level = risk_level(item.current_risk_score, config)
        item.status = "ended"
        item.ended_at = now
        await db.commit()
        await db.refresh(item)
    return _public_session_out(item)


@router.get("/attempts/{attempt_id}/proctoring/risk", response_model=ProctoringSessionOut)
async def get_public_proctoring_risk(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    item = await _own_public_proctoring_session(attempt, db)
    if item.status == "active":
        config = await resolve_session_proctoring_config(db, item)
        now = now_ist()
        item.current_risk_score = round(decay_score(item.current_risk_score or 0, item.last_score_at, now), 2)
        item.risk_level = risk_level(item.current_risk_score, config)
        item.last_score_at = now
        await db.commit()
        await db.refresh(item)
    return _public_session_out(item)


@router.get("/attempts/{attempt_id}/result", response_model=AttemptResult)
async def public_attempt_result(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    attempt: QuizAttempt = Depends(get_attempt_from_token),
):
    if not attempt.submitted:
        raise HTTPException(400, "Attempt not submitted yet")

    quiz_r = await db.execute(select(Quiz).where(Quiz.id == attempt.quiz_id))
    quiz = quiz_r.scalar_one_or_none()
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)

    show_results = bool(quiz.show_results if quiz else True)
    show_answers = bool(quiz.show_answers if quiz else False)
    allow_review = bool(quiz.allow_question_review if quiz else True)
    raw_answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    answers_out = {str(k): v for k, v in raw_answers.items()} if show_results else {}
    answer_status = compute_answer_status(questions, raw_answers) if show_results else {}
    # Detached copies -- never mutate the live Question rows (see the same
    # note in app/routers/user.py:result_detail).
    questions_out = (
        [QuestionOutWithAnswer.model_validate(q) for q in questions]
        if (allow_review and show_results) else []
    )
    if not show_answers and show_results:
        for q in questions_out:
            if q.question_type in ("multiple_choice", "true_false"):
                q.correct_option = None
            if q.question_type == "multiple_select":
                q.correct_options = []
            if q.question_type == "short_answer":
                q.expected_answers = []
            if q.question_type == "matching":
                q.matching_data = {}

    return AttemptResult(
        id=attempt.id, quiz_id=attempt.quiz_id, user_id=None,
        score=attempt.score if show_results else 0,
        total=attempt.total, submitted=attempt.submitted,
        started_at=attempt.started_at, submitted_at=attempt.submitted_at,
        quiz_title=quiz.title if quiz else None,
        difficulty=quiz.difficulty.value if quiz else None,
        guest_name=attempt.guest_name, guest_email=attempt.guest_email,
        status=attempt.status, percentage=attempt.percentage if show_results else 0,
        total_points=attempt.total_points, time_spent_seconds=attempt.time_spent_seconds,
        attempt_number=attempt.attempt_number, passed=attempt.passed if show_results else None,
        auto_submitted=attempt.auto_submitted,
        question_order=attempt.question_order or [], bookmarks=attempt.bookmarks or [],
        question_times=attempt.question_times or {},
        answers=answers_out,
        questions=questions_out,
        answer_status=answer_status,
        show_answers=show_answers,
    )
