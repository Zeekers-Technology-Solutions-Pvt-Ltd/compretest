import logging
import os

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from sqlalchemy import select, func, or_, asc, desc
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from typing import List, Optional
import secrets
import csv
import io
from pathlib import Path
from datetime import datetime
from app.database import get_db
from app.models.quiz import Quiz, Question, QuizAttempt, AttemptActivity, QuizQuestion, QuestionSet, now_ist
from app.models.user import User, UserRole
from app.models.quiz import Group, GroupMember, TestAssignment
from app.models.organization import Organization
from app.core import email_client, imagekit_client
from app.services import org_email
from app.services import email_templates
from app.schemas.quiz import (
    QuizCreate, QuizUpdate, QuizOut, QuizDetail,AdminQuizDetail,
    QuestionCreate, QuestionOut, QuestionOutWithAnswer, QuestionReorderRequest,
    BulkDeleteQuestionsRequest, BulkDeleteQuestionsResponse,
    AttemptOut, AttemptActivityOut, PublicLinkOut,
    BulkPublicLinkRequest, BulkPublicLinkResultItem, BulkPublicLinkResponse,
    AttemptGradeRequest, AttemptGradingOut, GradableAnswerOut,
    AIGradeRequest, AIGradeResponseOut, AIGradeSuggestionOut,
    AttemptResult, QuizAnalyticsOut, AnalyticsTestSummary,
    AnalyticsQuestionOut, AnalyticsCategoryOut, LeaderboardOut, LeaderboardEntryOut,
    GroupCreate, GroupUpdate, GroupOut, GroupMemberOut, GroupMemberAddRequest,
    GroupInviteOut, GroupInviteCreateRequest, TestAssignmentCreate, TestAssignmentOut,
    SendResultEmailRequest, SendResultEmailResultItem, SendResultEmailResponse,
    SendQuizLinkRequest, SendQuizLinkResultItem, SendQuizLinkResponse,
    CreateGuestAccountsRequest, CreateGuestAccountsResultItem, CreateGuestAccountsResponse,
    GenerateSetsRequest, GenerateSetsResponse, QuestionSetOut, PublishSetRequest,
)
from app.schemas.user import UserOut, AdminStudentCreate, AdminStudentUpdate
from app.models.exam import Exam, ExamSubject, ExamCategoryEnum
from app.schemas.exam import (
    ExamOut, ExamDetailOut, ExamCreate, ExamUpdate,
    ExamSubjectOut, ExamSubjectCreate, ExamSubjectUpdate,
)
from app.core.security import get_admin_user, get_super_admin_user, hash_password
from app.services.question_types import validate_question_data, score_attempt, grade_question, compute_answer_status
from app.services.quiz_lifecycle import validate_quiz_configuration
from app.services import question_bank
from app.services.ai_grading import grade_essay_answers_with_ai
from app.services.percentile import compute_quiz_percentiles, FINAL_STATUSES
from app.services.rbac import scope_owned, scope_students, PlatformScope
from app.services.risk_score import weight_for

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])


def _frontend_base_url() -> str:
    """Best-effort base URL for building a student-facing link inside an
    email (see send_quiz_link_email calls below and _reminder_dispatcher
    in app/main.py). The backend has no built-in notion of the frontend's
    public origin, so: prefer an explicit FRONTEND_URL, then fall back to
    the first entry in ALLOWED_ORIGINS (already set correctly in most
    deployments for CORS), then finally a local-dev default so this never
    raises even on a bare-bones .env.
    """
    explicit = os.getenv("FRONTEND_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip() and o.strip() != "*"]
    if origins:
        return origins[0].rstrip("/")
    return "http://localhost:5173"


def _quiz_link(quiz_id: int) -> str:
    return f"{_frontend_base_url()}/quiz/{quiz_id}"

# Question / option image uploads (Question Customization module). Same
# cap + allow-list as profile pictures (see app/routers/auth.py) — kept as
# a local constant here rather than importing auth's, since the two are
# allowed to diverge independently in the future.
MAX_QUESTION_IMAGE_BYTES = 5 * 1024 * 1024  # 5MB
ALLOWED_QUESTION_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
ALLOWED_QUESTION_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def _matches_image_signature(contents: bytes, content_type: str) -> bool:
    """Check the media bytes as well as the user-controlled MIME header.

    This deliberately keeps the accepted formats small and rejects SVG (which
    can contain script) and files that merely *claim* to be an image.
    """
    signatures = {
        "image/jpeg": (b"\xff\xd8\xff",),
        "image/png": (b"\x89PNG\r\n\x1a\n",),
        "image/gif": (b"GIF87a", b"GIF89a"),
        "image/webp": (b"RIFF",),
    }
    if content_type == "image/webp":
        return contents.startswith(b"RIFF") and len(contents) >= 12 and contents[8:12] == b"WEBP"
    return any(contents.startswith(signature) for signature in signatures.get(content_type, ()))


async def _read_validated_image(file: UploadFile) -> bytes:
    """Shared MIME-type + size validation for question/option image
    uploads. Never trusts the original filename (see
    app/core/imagekit_client.py, which re-derives a safe, unique storage
    name from server-controlled ids regardless of what's passed here)."""
    if file.content_type not in ALLOWED_QUESTION_IMAGE_TYPES:
        raise HTTPException(400, "Only JPEG, PNG, WEBP or GIF images are allowed")
    if Path(file.filename or "").suffix.lower() not in ALLOWED_QUESTION_IMAGE_EXTENSIONS:
        raise HTTPException(400, "Image filename must have a JPEG, PNG, WEBP or GIF extension")
    contents = await file.read()
    if not contents:
        raise HTTPException(400, "Uploaded file is empty")
    if len(contents) > MAX_QUESTION_IMAGE_BYTES:
        raise HTTPException(400, "Image must be smaller than 5MB")
    if not _matches_image_signature(contents, file.content_type):
        raise HTTPException(400, "Image contents do not match the declared file type")
    return contents


async def _maybe_email_result(db: AsyncSession, quiz: Quiz, attempt: QuizAttempt, to_email: Optional[str], to_name: Optional[str]):
    """Fire-and-forget quiz-result email, shared by the student/guest
    submit flows (app/routers/user.py, app/routers/public.py) and, here,
    the admin manual-grading flow — the point where a quiz with essay
    questions actually gets a final score. Never raises. Sends via the
    quiz's own organization's SMTP settings if configured (see
    app/services/org_email.py), falling back to the platform-wide .env
    config otherwise. Content comes from the org's own customized "result"
    template if they've set one (see app/services/email_templates.py),
    otherwise the built-in default -- except when show_results is off for
    this quiz, which always uses a fixed minimal confirmation instead (see
    the identical carve-out + rationale in app/routers/user.py's
    _maybe_email_result)."""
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
    try:
        await run_in_threadpool(
            email_client.send_custom_email,
            to_email, subject, text_body, html_body, smtp_config,
        )
    except Exception:
        logger.exception("Failed to send result email for attempt %s", attempt.id)


async def _resolve_quiz_recipients(db: AsyncSession, quiz: Quiz, group_ids: Optional[List[int]] = None) -> List[User]:
    """Shared recipient-resolution rules used by both the notify-on-publish
    email (_notify_quiz_available below) and the 1-hour-before-start
    reminder (_reminder_dispatcher in app/main.py):

    - group_ids explicit -> only those groups' members.
    - group_ids None, quiz.audience == 'all' -> every non-admin user.
    - group_ids None, quiz.audience == 'group' -> members of whichever
      group(s) are currently assigned via TestAssignment; [] if none are
      assigned yet (never falls back to "everyone").
    - group_ids None, quiz.audience == 'public_catalog' -> [] always. A
      public exam-catalog quiz (see app/models/exam.py) is meant to be
      discovered anonymously via /exams -- it has no roster of org
      students to notify, and must never fall into the 'all' branch and
      blast every student in the organization just because it isn't
      'group'.
    """
    if group_ids is None:
        if quiz.audience == "public_catalog":
            return []
        if quiz.audience != "group":
            return (await db.execute(select(User).where(User.is_admin == False))).scalars().all()
        assigned = (await db.execute(
            select(TestAssignment.group_id).where(
                TestAssignment.quiz_id == quiz.id, TestAssignment.group_id.is_not(None)
            )
        )).scalars().all()
        group_ids = list({gid for gid in assigned if gid is not None})
        if not group_ids:
            return []
    user_ids = (await db.execute(
        select(GroupMember.student_id).where(GroupMember.group_id.in_(group_ids)).distinct()
    )).scalars().all()
    if not user_ids:
        return []
    return (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()


async def _notify_quiz_available(db: AsyncSession, quiz: Quiz, group_ids: Optional[List[int]] = None, group_name: Optional[str] = None):
    """Email students that a quiz is now available to take.

    - If group_ids is given explicitly (a specific group was just assigned
      to an already-published quiz), only that group's members are
      notified -- so students in groups assigned earlier don't get a
      duplicate email for a quiz they were already told about.
    - If group_ids is None (a quiz just became 'ready' via create/update),
      this follows the quiz's explicit `audience`: "all" notifies every
      non-admin user regardless of any group assignments; "group" looks up
      whichever group(s) are currently assigned and notifies only their
      members -- notifying no one at all if audience is "group" but no
      group has been assigned yet, rather than falling back to "everyone"
      (see app/services/quiz_access.py for why that inference was removed).

    Best-effort: SMTP failures are logged, never raised, so a notification
    problem never blocks the create/update/assign request that triggered
    it. Called with `quiz` already committed/refreshed by the caller.
    Sends via the quiz's own organization's SMTP settings if configured
    (see app/services/org_email.py), falling back to the platform-wide
    .env config otherwise.
    """
    smtp_config = await org_email.get_org_smtp_config(db, quiz.organization_id)
    if not email_client.is_configured(smtp_config):
        logger.warning("Quiz %s became available but SMTP is not configured — skipping notification emails", quiz.id)
        return

    recipients = await _resolve_quiz_recipients(db, quiz, group_ids)
    if not recipients:
        return

    for student in recipients:
        if not student.email:
            continue
        try:
            await run_in_threadpool(
                email_client.send_quiz_available_email,
                to_email=student.email,
                to_name=student.name or student.username,
                quiz_title=quiz.title,
                scheduled_start=quiz.scheduled_start,
                scheduled_end=quiz.scheduled_end,
                duration_minutes=quiz.duration_minutes,
                group_name=group_name,
                smtp_config=smtp_config,
            )
        except Exception:
            logger.exception("Failed to send quiz-available email to %s for quiz %s", student.email, quiz.id)


async def send_quiz_start_reminders(db: AsyncSession, quiz: Quiz) -> int:
    """Emails every resolved recipient (see _resolve_quiz_recipients above)
    a "starts soon" link for this quiz. Called by _reminder_dispatcher in
    app/main.py once per quiz, right after it flips reminder_sent_at so a
    slow send (or a crash mid-batch) can never cause a duplicate run --
    the caller commits that flag BEFORE this is invoked. Returns how many
    emails were actually sent, purely for logging.
    """
    smtp_config = await org_email.get_org_smtp_config(db, quiz.organization_id)
    if not email_client.is_configured(smtp_config):
        logger.warning("Quiz %s reminder due but SMTP is not configured — skipping", quiz.id)
        return 0
    recipients = await _resolve_quiz_recipients(db, quiz)
    if not recipients:
        return 0
    link = _quiz_link(quiz.id)
    sent = 0
    for student in recipients:
        if not student.email:
            continue
        try:
            subject, text_body, html_body = await email_templates.render_template(
                db, quiz.organization_id, "quiz_invite",
                email_templates.quiz_invite_context(
                    student.name or student.username, quiz.title, link,
                    scheduled_start=quiz.scheduled_start, duration_minutes=quiz.duration_minutes,
                    reminder=True,
                ),
            )
            await run_in_threadpool(
                email_client.send_custom_email,
                student.email, subject, text_body, html_body, smtp_config,
            )
            sent += 1
        except Exception:
            logger.exception("Failed to send start-reminder email to %s for quiz %s", student.email, quiz.id)
    return sent


def _parse_boolish(value: str) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_correct_answer(question_type: str, value: str):
    value = (value or "").strip()
    if question_type in {"multiple_choice", "true_false"}:
        if not value:
            raise ValueError("correct_answer is required")
        if value.isdigit():
            return int(value)
        lookup = {"true": 0, "false": 1, "a": 0, "b": 1, "c": 2, "d": 3}
        if value.lower() in lookup:
            return lookup[value.lower()]
        raise ValueError("correct_answer must be an option index, A-D, or True/False")
    if question_type == "multiple_select":
        if not value:
            raise ValueError("correct_answer is required")
        parts = [p.strip() for p in value.split("|") if p.strip()]
        out = []
        for part in parts:
            if not part.isdigit():
                raise ValueError("multiple_select correct_answer must be pipe-separated indices")
            out.append(int(part))
        return out
    if question_type == "short_answer":
        return [p.strip() for p in value.split("|") if p.strip()]
    return value


def _parse_match_pairs(value: str):
    """Parses the `match_pairs` CSV column for the `matching` question
    type: pipe-separated "term:definition" pairs, e.g.
    "Python:Language|Git:Version Control". Right-side definitions that
    repeat verbatim across pairs are deduped into one option (matching
    several terms to the same right-hand option), matching what the
    Matching question editor already allows in the UI."""
    pairs = [p.strip() for p in (value or "").split("|") if p.strip()]
    if len(pairs) < 2:
        raise ValueError("match_pairs needs at least 2 'term:definition' pairs, separated by |")
    left, right, mapping = [], [], {}
    for pair in pairs:
        if ":" not in pair:
            raise ValueError("match_pairs entries must be 'term:definition', separated by |")
        term, definition = pair.split(":", 1)
        term, definition = term.strip(), definition.strip()
        if not term or not definition:
            raise ValueError("match_pairs terms/definitions cannot be empty")
        left.append(term)
        if definition not in right:
            right.append(definition)
        mapping[str(len(left) - 1)] = right.index(definition)
    return {"left": left, "right": right, "correct_mapping": mapping}


def _row_error(row_num: int, message: str):
    return {"row": row_num, "error": message}


def _build_question_from_row(row: dict) -> QuestionCreate:
    qtype = str(row.get("question_type", "")).strip()
    if qtype not in {"multiple_choice", "true_false", "multiple_select", "short_answer", "essay", "matching"}:
        raise ValueError(f"Unknown question_type '{qtype}' -- must be one of multiple_choice, true_false, multiple_select, short_answer, essay, matching")
    if qtype not in {"essay", "matching"} and not str(row.get("correct_answer", "")).strip():
        raise ValueError("Missing required field: correct_answer")
    if qtype == "matching" and not str(row.get("match_pairs", "")).strip():
        raise ValueError("Missing required field: match_pairs")
    
    data = QuestionCreate(
        text=str(row.get("question", "")).strip(),
        question_type=qtype,
        options=[str(row.get(f"option_{c}", "")).strip() for c in ("a", "b", "c", "d") if str(row.get(f"option_{c}", "")).strip()],
        correct_option=None,
        correct_options=[],
        partial_scoring=False,
        expected_answers=[],
        case_sensitive=False,
        matching_data={},
        explanation=(row.get("explanation") or "").strip() or None,
        points=float(row.get("points", 1) or 1),
        tags=[t.strip() for t in str(row.get("tags", "")).split(",") if t.strip()],
        category=(row.get("category") or "").strip() or None,
        difficulty=(row.get("difficulty") or "").strip() or None,
        is_active=True,
        negative_marks=float(row.get("negative_marks", 0) or 0),
    )
    
    if qtype in {"multiple_choice", "true_false"}:
        data.correct_option = _parse_correct_answer(qtype, row.get("correct_answer", ""))
    elif qtype == "multiple_select":
        data.correct_options = _parse_correct_answer(qtype, row.get("correct_answer", ""))
    elif qtype == "short_answer":
        data.expected_answers = _parse_correct_answer(qtype, row.get("correct_answer", ""))
    elif qtype == "matching":
        data.matching_data = _parse_match_pairs(row.get("match_pairs", ""))
    # essay needs no correct_answer / options at all
    validate_question_data(data)
    return data


def _serialize_group(group: Group) -> GroupOut:
    members = [
        GroupMemberOut(
            student_id=gm.student.id,
            username=gm.student.username,
            name=gm.student.name,
            email=gm.student.email,
        )
        for gm in group.members
        if gm.student
    ]
    return GroupOut(
        id=group.id,
        owner_id=group.owner_id,
        name=group.name,
        description=group.description,
        created_at=group.created_at,
        updated_at=group.updated_at,
        member_count=len(members),
        members=members,
        invite_token=group.invite_token,
        invitation_enabled=group.invitation_enabled,
        invitation_max_uses=group.invitation_max_uses,
        invitation_use_count=group.invitation_use_count,
        is_open=bool(group.is_open),
        chat_enabled=bool(group.chat_enabled),
    )


async def _get_owned_group_or_404(db: AsyncSession, group_id: int, current_user: User) -> Group:
    """Despite the name (kept to avoid touching every call site), this is
    now visibility-scoped rather than strictly owner-scoped: an org Admin
    can reach any group in their organization (see scope_owned() in
    app/services/rbac.py), a Manager only their own."""
    q = scope_owned(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student))
        .where(Group.id == group_id),
        Group,
        current_user,
    )
    result = await db.execute(q)
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(404, "Group not found")
    return group


def _group_invite_out(group: Group, owner_name: Optional[str], member_count: int) -> GroupInviteOut:
    uses_remaining = (
        max(0, group.invitation_max_uses - group.invitation_use_count)
        if group.invitation_max_uses is not None else None
    )
    return GroupInviteOut(
        group_id=group.id,
        group_name=group.name,
        description=group.description,
        owner_name=owner_name,
        invite_token=group.invite_token or "",
        member_count=member_count,
        invitation_enabled=group.invitation_enabled,
        invitation_expires_at=group.invitation_expires_at,
        invitation_max_uses=group.invitation_max_uses,
        invitation_use_count=group.invitation_use_count,
        uses_remaining=uses_remaining,
    )


# ── Users ─────────────────────────────────────────────────
# The four-table "students this Manager can reach" join, extracted so the
# roster listing, the send-link recipient check, and the edit/delete
# routes below all agree on one definition of visibility instead of each
# carrying their own copy (or, in the edit/delete case, none at all).
def _manager_visible_student_ids(current_user: User):
    return (
        select(GroupMember.student_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(Group.owner_id == current_user.id)
        .union(
            select(TestAssignment.student_id)
            .where(
                TestAssignment.owner_id == current_user.id,
                TestAssignment.student_id.isnot(None),
            ),
            select(QuizAttempt.user_id)
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(
                Quiz.owner_id == current_user.id,
                QuizAttempt.user_id.isnot(None),
            ),
            select(User.id)
            .where(User.created_by_id == current_user.id),
        )
    )


async def _get_visible_user_or_404(db: AsyncSession, user_id: int, current_user: User) -> User:
    """The user, but only if this caller is allowed to see them at all.

    The edit/delete routes below used to look a user up by raw id with no
    scoping, so any admin or manager could edit or delete an account in a
    different organization by guessing its id. They now follow the same
    rules as the roster listing: a Super Admin reaches anyone, an org
    Admin only their own organization, a Manager only the students they
    can already see.
    """
    q = select(User).where(User.id == user_id)
    if current_user.role == UserRole.SUPER_ADMIN:
        pass
    elif current_user.role == UserRole.ADMIN:
        q = q.where(User.organization_id == current_user.organization_id)
    else:
        q = q.where(User.id.in_(_manager_visible_student_ids(current_user)))
    user = (await db.execute(q)).scalar_one_or_none()
    if not user:
        raise HTTPException(404, "User not found")
    return user


@router.get("/users", response_model=List[UserOut])
async def list_users(
    role: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    """Student roster -- see scope_students()/scope_owned() in
    app/services/rbac.py for the org-vs-manager visibility rules this
    follows.

    - role == admin   -> every user in the organization (students,
                         managers, and the admin themself), same shape as
                         the original single-tenant behaviour.
    - role == manager -> only students reachable through something this
                         manager owns: a group they created, a quiz they
                         assigned directly to a student, a quiz they own
                         that the student has attempted, or a student
                         account they created directly (Student Management
                         "add" / CSV import -- see User.created_by_id).
                         This is the manager-branch join scope_students()
                         deliberately leaves to the caller (its docstring)
                         since "owned" here spans four different tables.
                         Never includes other managers/admins -- unlike the
                         admin branch, a manager only ever sees students.

    `role` (query param, e.g. ?role=student) filters the *result* by
    User.role -- "student", "manager", or "admin". Only meaningful for an
    org Admin caller, since a Manager's own listing above is already
    students-only (filtering it to "manager"/"admin" would just return
    nothing, which is correct: a Manager never sees other managers/admins
    here regardless of this filter).
    """
    if current_user.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        # Super Admin: every account on the platform, across every
        # organization -- optionally narrowed to one org (or to the
        # self-registered, org-less accounts) via ?organization_id= /
        # ?public=true. See PlatformScope in app/services/rbac.py.
        query = scope_students(select(User), current_user, scope)
    else:
        owned_student_ids = _manager_visible_student_ids(current_user)
        query = select(User).where(User.id.in_(owned_student_ids))
    if role:
        query = query.where(User.role == role)
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/users", response_model=UserOut, status_code=201)
async def create_student(
    data: AdminStudentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Create a user from the Users / Student Management page. Mirrors the
    uniqueness + password rules of self-registration (see POST
    /auth/register) so an admin-created account behaves identically to
    one the student signed up for themselves.

    data.role selects what gets created (see AdminStudentCreate):
    - "student" (default): as before.
    - "manager": allowed for an org Admin (creates into their own
      organization) or a Super Admin (creates into data.organization_id) --
      a Manager attempting this gets a 403, same access rule as
      POST /admin/managers.
    Any other value is rejected.

    data.organization_id is Super Admin only: since they have no
    organization_id of their own, they must say which organization the
    new account belongs to. An org Admin/Manager ignores this field
    entirely and always creates inside their own organization -- so a
    Manager can't use it to plant an account in someone else's org.
    """
    requested_role = (data.role or UserRole.STUDENT).strip().lower()
    if requested_role not in (UserRole.STUDENT, UserRole.MANAGER):
        raise HTTPException(400, "role must be 'student' or 'manager'")
    if requested_role == UserRole.MANAGER and current_user.role not in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
        raise HTTPException(403, "Only an organization admin can create manager accounts")
    if len(data.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    # Emails are matched case-insensitively, so an address already used by an
    # organization account can never be re-used for another (e.g. public) one.
    data.email = data.email.strip().lower()
    existing = await db.execute(select(User).where(
        (User.username == data.username) | (func.lower(User.email) == data.email)
    ))
    if existing.scalars().first():
        raise HTTPException(400, "A user with this username or email already exists")

    if current_user.role == UserRole.SUPER_ADMIN:
        if not data.organization_id:
            raise HTTPException(400, "organization_id is required when a Super Admin creates a user")
        org = await db.get(Organization, data.organization_id)
        if not org:
            raise HTTPException(404, "Organization not found")
        target_org_id = data.organization_id
    else:
        target_org_id = current_user.organization_id

    is_manager = requested_role == UserRole.MANAGER
    user = User(
        name=data.name.strip(),
        username=data.username.strip(),
        email=data.email,
        hashed_password=hash_password(data.password),
        is_admin=is_manager,
        role=UserRole.MANAGER if is_manager else UserRole.STUDENT,
        organization_id=target_org_id,
        created_by_id=current_user.id,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.put("/users/{user_id}", response_model=UserOut)
async def update_student(
    user_id: int,
    data: AdminStudentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    user = await _get_visible_user_or_404(db, user_id, current_user)

    if data.username is not None:
        username = data.username.strip()
        if not username:
            raise HTTPException(400, "Username can't be empty")
        if username != user.username:
            clash = (await db.execute(
                select(User).where(User.username == username, User.id != user_id)
            )).scalar_one_or_none()
            if clash:
                raise HTTPException(400, "Username already in use")
            user.username = username

    if data.email is not None and data.email != user.email:
        clash = (await db.execute(
            select(User).where(User.email == data.email, User.id != user_id)
        )).scalar_one_or_none()
        if clash:
            raise HTTPException(400, "Email already in use")
        user.email = data.email

    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Name can't be empty")
        user.name = name

    if data.password:
        if len(data.password) < 6:
            raise HTTPException(400, "Password must be at least 6 characters")
        user.hashed_password = hash_password(data.password)

    await db.commit()
    await db.refresh(user)
    return user


@router.delete("/users/{user_id}", status_code=204)
async def delete_student(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    if user_id == current_user.id:
        raise HTTPException(400, "You can't delete your own account")
    user = await _get_visible_user_or_404(db, user_id, current_user)
    if user.role == UserRole.SUPER_ADMIN:
        raise HTTPException(400, "Super admin accounts can't be deleted")
    if user.is_admin and current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(403, "Only a super admin can delete admin accounts")
    try:
        await db.delete(user)
        await db.commit()
    except IntegrityError:
        # quiz_attempts.user_id has no ON DELETE clause, so a student who
        # has taken at least one quiz can't be hard-deleted without either
        # deleting their attempt history too or nulling it out — neither of
        # which an admin should trigger silently from this button. Group
        # membership / test assignments cascade fine on their own; this is
        # the one FK that blocks the delete.
        await db.rollback()
        raise HTTPException(
            409,
            "This student has quiz attempts on record and can't be deleted. "
            "Remove or reassign their attempts first.",
        )


# ── Student bulk import (CSV) ────────────────────────────
# Mirrors the question-bank CSV import above (POST
# /admin/quizzes/{id}/questions/import-csv) -- same "parse everything,
# validate every row, only commit if the whole file is clean" shape, so
# admins get one clear list of what to fix rather than a half-imported
# roster. `password` is optional per row: leave it blank and a random
# password is generated and (if SMTP is configured) emailed to the
# student, exactly like POST /admin/attempts/create-guest-accounts does
# for guest attempts.
STUDENT_IMPORT_HEADERS = ["name", "username", "email", "password", "role"]


@router.get("/users/import-template")
async def download_student_import_template(_=Depends(get_admin_user)):
    """Downloadable CSV template for POST /users/import-csv below --
    correct headers plus three example rows: a student with a password
    supplied, a student left blank to show that's allowed, and a manager
    (role column accepts "student" or "manager" -- blank defaults to
    "student"; a manager row from a non-admin caller is rejected the same
    way POST /users already rejects one, see requested_role handling in
    import_students_csv below)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(STUDENT_IMPORT_HEADERS)
    writer.writerow(["Jane Doe", "janedoe", "jane.doe@example.com", "", "student"])
    writer.writerow(["John Smith", "johnsmith", "john.smith@example.com", "Passw0rd1", "student"])
    writer.writerow(["Alex Manager", "alexmanager", "alex.manager@example.com", "", "manager"])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="student_import_template.csv"'},
    )


class _TabularRows(list):
    """Rows (list of dicts) read from an uploaded CSV or Excel file."""
    fieldnames: list = []


async def _read_tabular_upload(file: UploadFile) -> "_TabularRows":
    """Read an uploaded .csv or .xlsx into dict rows keyed by the header row,
    so every bulk import accepts either format with the same column names."""
    raw = await file.read()
    name = (file.filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise HTTPException(500, "Excel import is not available on this server yet. Please upload a CSV file.")
        try:
            workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            sheet = workbook.active
            iterator = sheet.iter_rows(values_only=True)
            header = next(iterator, None) or []
        except Exception:
            raise HTTPException(400, "Could not read this Excel file. Save it as .xlsx and try again.")
        fields = [str(h).strip() if h is not None else "" for h in header]
        rows = _TabularRows()
        for cells in iterator:
            if cells is None or all(c is None or str(c).strip() == "" for c in cells):
                continue
            row = {}
            for index, value in enumerate(cells):
                if index >= len(fields) or not fields[index]:
                    continue
                if value is None:
                    row[fields[index]] = ""
                elif isinstance(value, float) and value.is_integer():
                    row[fields[index]] = str(int(value))
                else:
                    row[fields[index]] = str(value)
            rows.append(row)
        rows.fieldnames = [f for f in fields if f]
        return rows
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace")))
    # Spreadsheet exports often carry trailing rows that are empty ("", "", "").
    # They are not data, so they must not surface as "missing required fields".
    rows = _TabularRows(
        r for r in reader
        if any((v or "").strip() for v in r.values() if isinstance(v, str))
    )
    rows.fieldnames = list(reader.fieldnames or [])
    return rows


@router.post("/users/import-csv")
async def import_students_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Bulk-create student (or manager) accounts from a CSV (see the
    template above). Required columns: name, username, email. `password`
    is optional -- a random one is generated per row when left blank, and
    emailed to the new user if SMTP is configured (the plaintext password
    is only echoed back in the response for rows where that email could
    NOT be sent, so the admin has a way to hand it over manually).
    `role` is optional and defaults to "student" when blank; "manager" is
    only permitted when the importing user is an org Admin (current_user.
    role == UserRole.ADMIN) -- same rule POST /users enforces for a single
    add, see create_student above. A manager row from a non-admin caller
    is reported as a row error rather than silently downgraded to student,
    so the admin notices and re-uploads with the right account instead of
    ending up with an unexpectedly-scoped user. Duplicate usernames/emails
    -- against existing accounts, or against an earlier row in the same
    file -- are reported as row errors. Like the question CSV import, if
    any row fails validation nothing is created -- fix the file and
    re-upload rather than ending up with a half-imported roster."""
    reader = await _read_tabular_upload(file)

    existing_usernames = {u.lower() for u in (await db.execute(select(User.username))).scalars().all()}
    existing_emails = {e.lower() for e in (await db.execute(select(User.email))).scalars().all()}
    seen_usernames = set()
    seen_emails = set()

    errors = []
    rows = []
    for idx, row in enumerate(reader, start=2):
        name = str(row.get("name", "")).strip()
        username = str(row.get("username", "")).strip()
        email = str(row.get("email", "")).strip().lower()
        password = str(row.get("password", "")).strip()
        role = str(row.get("role", "")).strip().lower() or UserRole.STUDENT

        missing = [f for f, v in (("name", name), ("username", username), ("email", email)) if not v]
        if missing:
            errors.append(_row_error(idx, f"Missing required fields: {', '.join(missing)}"))
            continue
        if "@" not in email or "." not in email.split("@")[-1]:
            errors.append(_row_error(idx, "Invalid email address"))
            continue
        if role not in (UserRole.STUDENT, UserRole.MANAGER):
            errors.append(_row_error(idx, "role must be 'student' or 'manager'"))
            continue
        if role == UserRole.MANAGER and current_user.role != UserRole.ADMIN:
            errors.append(_row_error(idx, "Only an organization admin can import manager accounts"))
            continue
        if password and len(password) < 6:
            errors.append(_row_error(idx, "Password must be at least 6 characters"))
            continue
        if username.lower() in existing_usernames or username.lower() in seen_usernames:
            errors.append(_row_error(idx, f"Username '{username}' is already in use"))
            continue
        if email in existing_emails or email in seen_emails:
            errors.append(_row_error(idx, f"Email '{email}' is already in use"))
            continue

        seen_usernames.add(username.lower())
        seen_emails.add(email)
        generated = not password
        rows.append((idx, name, username, email, password or secrets.token_urlsafe(9), generated, role))

    if errors:
        return {"inserted": 0, "errors": errors, "created": []}

    smtp_config = await org_email.get_org_smtp_config(db, current_user.organization_id)

    created = []
    for idx, name, username, email, password, generated, role in rows:
        is_manager = role == UserRole.MANAGER
        user = User(
            name=name, username=username, email=email,
            hashed_password=hash_password(password), is_admin=is_manager,
            role=UserRole.MANAGER if is_manager else UserRole.STUDENT,
            organization_id=current_user.organization_id,
            created_by_id=current_user.id,
        )
        db.add(user)
        try:
            await db.commit()
        except IntegrityError:
            # Astronomically unlikely given the pre-checks above (another
            # request could have raced us between the check and the
            # insert), but guard it anyway rather than letting it 500.
            await db.rollback()
            errors.append(_row_error(idx, "Username or email already exists"))
            continue
        await db.refresh(user)

        email_sent = False
        if generated and email_client.is_configured(smtp_config):
            try:
                await run_in_threadpool(
                    email_client.send_account_credentials_email,
                    email, name, username, password,
                    smtp_config=smtp_config,
                )
                email_sent = True
            except Exception:
                logger.exception("Failed to send account-credentials email for imported user %s", username)

        created.append({
            "row": idx, "name": name, "username": username, "email": email,
            "role": role,
            "password": None if (email_sent or not generated) else password,
            "email_sent": email_sent,
        })

    return {"inserted": len(created), "errors": errors, "created": created}


@router.get("/groups", response_model=List[GroupOut])
async def list_groups(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    q = scope_owned(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student))
        .order_by(Group.created_at.desc()),
        Group,
        current_user,
    )
    result = await db.execute(q)
    return [_serialize_group(group) for group in result.scalars().all()]


@router.post("/groups", response_model=GroupOut, status_code=201)
async def create_group(data: GroupCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    group = Group(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        name=data.name.strip(),
        description=data.description,
        is_open=data.is_open,
    )
    db.add(group)
    await db.commit()
    await db.refresh(group)
    result = await db.execute(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student))
        .where(Group.id == group.id)
    )
    return _serialize_group(result.scalar_one())


@router.post("/groups/{group_id}/invite", response_model=GroupInviteOut)
async def create_group_invite(
    group_id: int,
    data: Optional[GroupInviteCreateRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Enable the invite link, generating a token the first time. Reuses
    the existing token (and usage count) if one is already set — use the
    /regenerate endpoint below to rotate it instead."""
    group = await _get_owned_group_or_404(db, group_id, current_user)
    if not group.invite_token:
        group.invite_token = secrets.token_urlsafe(24)
        group.invitation_use_count = 0
    group.invitation_enabled = True
    if data is not None and data.max_uses is not None:
        group.invitation_max_uses = data.max_uses
    await db.commit()
    await db.refresh(group)
    owner = await db.execute(select(User).where(User.id == group.owner_id))
    owner_user = owner.scalar_one_or_none()
    member_count = (await db.execute(select(func.count(GroupMember.student_id)).where(GroupMember.group_id == group.id))).scalar() or 0
    return _group_invite_out(group, owner_user.name if owner_user else None, member_count)


@router.post("/groups/{group_id}/invite/regenerate", response_model=GroupInviteOut)
async def regenerate_group_invite(
    group_id: int,
    data: Optional[GroupInviteCreateRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Rotate the invite token. The old link 404s immediately (see
    GET /user/groups/invite/{token}, which looks the token up directly)
    and the usage counter resets to 0. max_uses carries over unless a new
    value is passed."""
    group = await _get_owned_group_or_404(db, group_id, current_user)
    group.invite_token = secrets.token_urlsafe(24)
    group.invitation_use_count = 0
    group.invitation_enabled = True
    if data is not None and data.max_uses is not None:
        group.invitation_max_uses = data.max_uses
    await db.commit()
    await db.refresh(group)
    owner = await db.execute(select(User).where(User.id == group.owner_id))
    owner_user = owner.scalar_one_or_none()
    member_count = (await db.execute(select(func.count(GroupMember.student_id)).where(GroupMember.group_id == group.id))).scalar() or 0
    return _group_invite_out(group, owner_user.name if owner_user else None, member_count)


@router.delete("/groups/{group_id}/invite", response_model=GroupInviteOut)
async def revoke_group_invite(group_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    group = await _get_owned_group_or_404(db, group_id, current_user)
    group.invite_token = None
    group.invitation_enabled = False
    group.invitation_max_uses = None
    group.invitation_use_count = 0
    await db.commit()
    await db.refresh(group)
    member_count = (await db.execute(select(func.count(GroupMember.student_id)).where(GroupMember.group_id == group.id))).scalar() or 0
    return _group_invite_out(group, current_user.name, member_count)


@router.get("/groups/{group_id}/invite/qr")
async def group_invite_qr(
    group_id: int,
    data: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """PNG QR code encoding `data` — the full invite URL, built client-side
    from window.location.origin since the backend doesn't know the
    frontend's public origin. Ownership of the group is still checked so
    this can't be used as an open QR-generation proxy by non-owners.
    Requires the `qrcode` package (see requirements.txt)."""
    await _get_owned_group_or_404(db, group_id, current_user)
    if not data or len(data) > 2000:
        raise HTTPException(400, "Invalid QR data")
    try:
        import qrcode
    except ImportError:
        raise HTTPException(500, "QR code generation requires the 'qrcode' package — run pip install qrcode[pil] (or uv sync) and restart the server")
    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


def _assignment_out(assignment: TestAssignment) -> TestAssignmentOut:
    return TestAssignmentOut(
        id=assignment.id, owner_id=assignment.owner_id, quiz_id=assignment.quiz_id,
        quiz_title=assignment.quiz.title if assignment.quiz else "",
        student_id=assignment.student_id,
        group_id=assignment.group_id, group_name=assignment.group.name if assignment.group else None,
        assigned_at=assignment.assigned_at, due_at=assignment.due_at, status=assignment.status,
        available_from=assignment.available_from, available_until=assignment.available_until,
        max_attempts=assignment.max_attempts, time_limit_minutes=assignment.time_limit_minutes,
        is_active=assignment.is_active,
    )


@router.get("/quizzes/{quiz_id}/assignments", response_model=List[TestAssignmentOut])
async def list_quiz_assignments(quiz_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    q = scope_owned(
        select(TestAssignment).options(selectinload(TestAssignment.group), selectinload(TestAssignment.quiz))
        .where(TestAssignment.quiz_id == quiz_id).order_by(TestAssignment.id),
        TestAssignment,
        current_user,
    )
    assignments = (await db.execute(q)).scalars().all()
    return [_assignment_out(item) for item in assignments]


@router.post("/quizzes/{quiz_id}/assignments", response_model=TestAssignmentOut, status_code=201)
async def assign_quiz_to_group(quiz_id: int, data: TestAssignmentCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    if data.quiz_id != quiz_id or data.group_id is None or data.student_id is not None:
        raise HTTPException(400, "A group assignment requires this quiz_id and one group_id")
    if data.available_from and data.available_until and data.available_from >= data.available_until:
        raise HTTPException(400, "available_until must be after available_from")
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    group = await _get_owned_group_or_404(db, data.group_id, current_user)
    assignment = TestAssignment(owner_id=current_user.id, organization_id=current_user.organization_id, **data.model_dump())
    db.add(assignment)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "This quiz is already assigned to that group")
    assignment = (await db.execute(
        select(TestAssignment).options(selectinload(TestAssignment.group), selectinload(TestAssignment.quiz))
        .where(TestAssignment.id == assignment.id)
    )).scalar_one()
    if quiz.status == "ready":
        # Quiz is already published/live -- only the newly-assigned group
        # needs telling, not every student who was notified earlier.
        await _notify_quiz_available(db, quiz, group_ids=[data.group_id], group_name=group.name)
    return _assignment_out(assignment)


@router.delete("/assignments/{assignment_id}", status_code=204)
async def remove_quiz_assignment(assignment_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    assignment = (await db.execute(
        scope_owned(select(TestAssignment).where(TestAssignment.id == assignment_id), TestAssignment, current_user)
    )).scalar_one_or_none()
    if not assignment:
        raise HTTPException(404, "Assignment not found")
    await db.delete(assignment)
    await db.commit()


@router.put("/groups/{group_id}", response_model=GroupOut)
async def update_group(group_id: int, data: GroupUpdate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    group = await _get_owned_group_or_404(db, group_id, current_user)
    if data.name is not None:
      group.name = data.name.strip()
    if data.description is not None:
      group.description = data.description
    if data.is_open is not None:
      group.is_open = data.is_open
    await db.commit()
    await db.refresh(group)
    group = await _get_owned_group_or_404(db, group_id, current_user)
    return _serialize_group(group)


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    group = await _get_owned_group_or_404(db, group_id, current_user)
    await db.delete(group)
    await db.commit()


@router.post("/groups/{group_id}/members", response_model=GroupOut, status_code=201)
async def add_group_member(
    group_id: int,
    data: GroupMemberAddRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    group = await _get_owned_group_or_404(db, group_id, current_user)
    student = (await db.execute(select(User).where(User.id == data.student_id))).scalar_one_or_none()
    if not student:
        raise HTTPException(404, "Student not found")
    existing = (await db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.student_id == student.id)
    )).scalar_one_or_none()
    if not existing:
        db.add(GroupMember(group_id=group.id, student_id=student.id))
        await db.commit()
    group = await _get_owned_group_or_404(db, group_id, current_user)
    return _serialize_group(group)


@router.delete("/groups/{group_id}/members/{student_id}", response_model=GroupOut)
async def remove_group_member(
    group_id: int,
    student_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    group = await _get_owned_group_or_404(db, group_id, current_user)
    member = (await db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.student_id == student_id)
    )).scalar_one_or_none()
    if member:
        await db.delete(member)
        await db.commit()
    group = await _get_owned_group_or_404(db, group_id, current_user)
    return _serialize_group(group)


@router.get("/groups/invite/{invite_token}", response_model=GroupInviteOut)
async def get_group_invite(invite_token: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(
        select(Group)
        .options(selectinload(Group.members).selectinload(GroupMember.student), selectinload(Group.owner))
        .where(Group.invite_token == invite_token)
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(404, "Invite not found")
    return _group_invite_out(group, group.owner.name if group.owner else None, len(group.members))


@router.get("/stats")
async def dashboard_stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    # total_users used to be an unscoped platform-wide count even for an
    # org Admin, which made every org's dashboard show the same number.
    # It now follows the same visibility rules as everything else here:
    # org-wide for an Admin, platform-wide (optionally one org) for a
    # Super Admin.
    total_users = (await db.execute(
        scope_students(select(func.count(User.id)), current_user, scope)
    )).scalar()
    total_quizzes = (await db.execute(
        scope_owned(select(func.count(Quiz.id)), Quiz, current_user, scope)
    )).scalar()
    total_attempts = (await db.execute(
        scope_owned(
            select(func.count(QuizAttempt.id)).join(Quiz, Quiz.id == QuizAttempt.quiz_id),
            Quiz,
            current_user,
            scope,
        )
    )).scalar()
    # "Live" = started but not submitted, AND the quiz hasn't ended.
    # Without the quiz-end check, an attempt abandoned mid-quiz (tab closed,
    # browser crash, etc.) stays "submitted=False" forever and would
    # permanently inflate this count.
    now = now_ist()
    active_attempts = (await db.execute(
        scope_owned(
            select(func.count(QuizAttempt.id))
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(
                QuizAttempt.submitted == False,
                or_(Quiz.scheduled_end.is_(None), Quiz.scheduled_end >= now),
            ),
            Quiz,
            current_user,
            scope,
        )
    )).scalar()
    grading_pending = (await db.execute(
        scope_owned(
            select(func.count(QuizAttempt.id))
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(QuizAttempt.status == "grading_pending"),
            Quiz,
            current_user,
            scope,
        )
    )).scalar()
    return {
        "total_users": total_users,
        "total_quizzes": total_quizzes,
        "total_attempts": total_attempts,
        "live_takers": active_attempts,
        "grading_pending": grading_pending,
    }


@router.get("/attempts", response_model=List[AttemptOut])
async def all_attempts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    limit: int = 50,
    offset: int = 0,
    search: Optional[str] = None,
    status: Optional[str] = None,
    quiz_id: Optional[int] = None,
    user_id: Optional[int] = None,
    passed: Optional[bool] = None,
    sort_by: str = "date",
    sort_order: str = "desc",
    scope: PlatformScope = Depends(),
):
    """Most recent attempts across every quiz (not just a handful of
    quizzes), newest submissions first. Fixes the dashboard's old approach
    of only checking the first 5 quizzes returned by list_quizzes (which
    has no ORDER BY, so it isn't the same as "most recently active
    quizzes") — that meant quizzes created later, even if heavily attempted,
    never showed up in "Recent Attempts".
    """
    q = select(QuizAttempt).join(Quiz, Quiz.id == QuizAttempt.quiz_id).outerjoin(User, User.id == QuizAttempt.user_id)
    q = scope_owned(q, Quiz, current_user, scope)
    if quiz_id is not None:
        q = q.where(QuizAttempt.quiz_id == quiz_id)
    if user_id is not None:
        q = q.where(QuizAttempt.user_id == user_id)
    if status:
        q = q.where(QuizAttempt.status == status)
    if passed is not None:
        q = q.where(QuizAttempt.passed.is_(passed))
    if search:
        like = f"%{search}%"
        q = q.where(or_(
            Quiz.title.ilike(like),
            User.username.ilike(like),
            User.name.ilike(like),
            QuizAttempt.guest_name.ilike(like),
        ))
    sort_map = {
        "name": User.username,
        "score": QuizAttempt.score,
        "percentage": QuizAttempt.percentage,
        "duration": QuizAttempt.time_spent_seconds,
        "date": QuizAttempt.submitted_at,
        "status": QuizAttempt.status,
    }
    sort_col = sort_map.get(sort_by, QuizAttempt.submitted_at)
    # NULLS LAST regardless of direction -- submitted_at (and, less often,
    # percentage/score for in-progress attempts) is NULL for any attempt
    # that hasn't been submitted yet. Postgres defaults to NULLS FIRST on
    # DESC, which was shoving every in-progress/ungraded attempt to the
    # top of the list no matter what column or direction was requested --
    # looked exactly like "sorting doesn't work".
    order_clause = asc(sort_col).nulls_last() if sort_order.lower() == "asc" else desc(sort_col).nulls_last()
    q = q.order_by(order_clause, desc(QuizAttempt.started_at))
    result = await db.execute(q.offset(offset).limit(limit))
    attempts = result.scalars().all()
    quiz_ids = {a.quiz_id for a in attempts}
    user_ids = {a.user_id for a in attempts if a.user_id is not None}
    quizzes = {quiz.id: quiz for quiz in (await db.execute(select(Quiz).where(Quiz.id.in_(quiz_ids)))).scalars().all()} if quiz_ids else {}
    users = {user.id: user for user in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()} if user_ids else {}

    risk_by_attempt: dict = {}
    if attempts:
        from app.models.proctoring import ProctoringSession
        sessions = (await db.execute(
            select(ProctoringSession).where(ProctoringSession.attempt_id.in_([a.id for a in attempts]))
        )).scalars().all()
        for s in sessions:
            prev = risk_by_attempt.get(s.attempt_id)
            if prev is None or (s.current_risk_score or 0) > (prev.current_risk_score or 0):
                risk_by_attempt[s.attempt_id] = s

    enriched = []
    for a in attempts:
        quiz = quizzes.get(a.quiz_id)
        user = users.get(a.user_id)
        risk = risk_by_attempt.get(a.id)
        enriched.append(AttemptOut(
            risk_level=(risk.risk_level if risk else None),
            risk_score=(float(risk.current_risk_score or 0) if risk else None),
            id=a.id, quiz_id=a.quiz_id, user_id=a.user_id,
            score=a.score, total=a.total, submitted=a.submitted,
            started_at=a.started_at, submitted_at=a.submitted_at,
            quiz_title=quiz.title if quiz else None,
            difficulty=quiz.difficulty.value if quiz else None,
            user=UserOut.model_validate(user) if user else None,
            guest_name=a.guest_name, guest_email=a.guest_email,
            status=a.status, max_points=a.max_points, obtained_points=a.obtained_points,
            percentage=a.percentage, total_points=a.total_points,
            time_spent_seconds=a.time_spent_seconds, attempt_number=a.attempt_number,
            passed=a.passed, auto_submitted=a.auto_submitted,
            correct_answers=a.correct_answers, incorrect_answers=a.incorrect_answers,
            partial_answers=a.partial_answers, unanswered_questions=a.unanswered_questions,
            question_order=a.question_order or [], bookmarks=a.bookmarks or [],
        ))
    return enriched


class _BulkDeleteAttempts(BaseModel):
    ids: List[int]


async def _delete_attempts(db: AsyncSession, current_user: User, scope: "PlatformScope", ids: List[int]) -> int:
    """Delete attempts the caller may manage. The rows are shared with the
    student's own Results page, so they disappear there too. Answers and
    proctoring data go with them (ON DELETE CASCADE)."""
    from sqlalchemy import delete as sa_delete
    owned = scope_owned(
        select(QuizAttempt.id).join(Quiz, Quiz.id == QuizAttempt.quiz_id).where(QuizAttempt.id.in_(ids)),
        Quiz, current_user, scope,
    )
    allowed = [row for row in (await db.execute(owned)).scalars().all()]
    if not allowed:
        return 0
    await db.execute(sa_delete(QuizAttempt).where(QuizAttempt.id.in_(allowed)))
    await db.commit()
    return len(allowed)


@router.delete("/attempts/{attempt_id}")
async def delete_attempt(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    if not await _delete_attempts(db, current_user, scope, [attempt_id]):
        raise HTTPException(404, "Result not found")
    return {"deleted": 1}


@router.post("/attempts/bulk-delete")
async def bulk_delete_attempts(
    data: _BulkDeleteAttempts,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    if not data.ids:
        raise HTTPException(400, "No results selected")
    return {"deleted": await _delete_attempts(db, current_user, scope, data.ids[:500])}


@router.get("/attempts/export")
async def export_attempts_csv(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    search: Optional[str] = None,
    status: Optional[str] = None,
    quiz_id: Optional[int] = None,
    user_id: Optional[int] = None,
    passed: Optional[bool] = None,
    sort_by: str = "date",
    sort_order: str = "desc",
    scope: PlatformScope = Depends(),
):
    q = select(QuizAttempt).join(Quiz, Quiz.id == QuizAttempt.quiz_id).outerjoin(User, User.id == QuizAttempt.user_id)
    q = scope_owned(q, Quiz, current_user, scope)
    if quiz_id is not None:
        q = q.where(QuizAttempt.quiz_id == quiz_id)
    if user_id is not None:
        q = q.where(QuizAttempt.user_id == user_id)
    if status:
        q = q.where(QuizAttempt.status == status)
    if passed is not None:
        q = q.where(QuizAttempt.passed.is_(passed))
    if search:
        like = f"%{search}%"
        q = q.where(or_(
            Quiz.title.ilike(like),
            User.username.ilike(like),
            User.name.ilike(like),
            QuizAttempt.guest_name.ilike(like),
        ))
    sort_map = {
        "name": User.username,
        "score": QuizAttempt.score,
        "percentage": QuizAttempt.percentage,
        "duration": QuizAttempt.time_spent_seconds,
        "date": QuizAttempt.submitted_at,
        "status": QuizAttempt.status,
    }
    sort_col = sort_map.get(sort_by, QuizAttempt.submitted_at)
    # See the matching NULLS LAST comment in all_attempts() above -- same
    # fix, so CSV export order matches what's shown on screen.
    order_clause = asc(sort_col).nulls_last() if sort_order.lower() == "asc" else desc(sort_col).nulls_last()
    q = q.order_by(order_clause, desc(QuizAttempt.started_at))
    attempts = (await db.execute(q)).scalars().all()
    quiz_ids = {a.quiz_id for a in attempts}
    user_ids = {a.user_id for a in attempts if a.user_id is not None}
    quizzes = {quiz.id: quiz for quiz in (await db.execute(select(Quiz).where(Quiz.id.in_(quiz_ids)))).scalars().all()} if quiz_ids else {}
    users = {user.id: user for user in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()} if user_ids else {}

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Student", "Test", "Attempt", "Score", "Percentage", "Pass/fail", "Duration", "Started time", "Submitted time"])
    for attempt in attempts:
        quiz = quizzes.get(attempt.quiz_id)
        user = users.get(attempt.user_id)
        student = user.name or user.username if user else (attempt.guest_name or "—")
        writer.writerow([
            student,
            quiz.title if quiz else "—",
            attempt.attempt_number,
            attempt.obtained_points if attempt.obtained_points is not None else attempt.score,
            round(attempt.percentage or 0, 2),
            "Pass" if attempt.passed else ("Fail" if attempt.passed is not None else "—"),
            attempt.time_spent_seconds,
            attempt.started_at.isoformat() if attempt.started_at else "",
            attempt.submitted_at.isoformat() if attempt.submitted_at else "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="results-export.csv"'},
    )


@router.post("/attempts/send-result-email", response_model=SendResultEmailResponse)
async def send_result_email_batch(
    data: SendResultEmailRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Manual/batch result email from the admin Results page. The admin
    picks one or more attempts (checkboxes + "select all"), edits a single
    subject/body template (with {{placeholder}} tokens — see
    SendResultEmailRequest), and this fans it out to every selected
    attempt's guest/user email, substituting per-attempt. Independent of
    quiz.send_result_email — this is an explicit admin action, not the
    automatic on-submit email. One bad address/attempt never aborts the
    rest of the batch."""
    if not data.attempt_ids:
        raise HTTPException(400, "No attempts selected")
    if not data.subject.strip():
        raise HTTPException(400, "Subject is required")
    if not data.body.strip():
        raise HTTPException(400, "Email body is required")
    smtp_config = await org_email.get_org_smtp_config(db, current_user.organization_id)
    if not email_client.is_configured(smtp_config):
        raise HTTPException(400, "SMTP is not configured on the server")

    # Only attempts on quizzes visible to this admin/manager -- otherwise
    # a Manager could pass another manager's attempt ids and email their
    # students directly (see scope_owned() in app/services/rbac.py).
    attempts = (await db.execute(
        scope_owned(
            select(QuizAttempt)
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(QuizAttempt.id.in_(data.attempt_ids)),
            Quiz,
            current_user,
        )
    )).scalars().all()
    found_by_id = {a.id: a for a in attempts}

    quiz_ids = {a.quiz_id for a in attempts}
    user_ids = {a.user_id for a in attempts if a.user_id is not None}
    quizzes = {quiz.id: quiz for quiz in (await db.execute(select(Quiz).where(Quiz.id.in_(quiz_ids)))).scalars().all()} if quiz_ids else {}
    users = {user.id: user for user in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()} if user_ids else {}

    results: List[SendResultEmailResultItem] = []
    for attempt_id in data.attempt_ids:
        attempt = found_by_id.get(attempt_id)
        if not attempt:
            results.append(SendResultEmailResultItem(attempt_id=attempt_id, sent=False, error="Attempt not found"))
            continue

        quiz = quizzes.get(attempt.quiz_id)
        user = users.get(attempt.user_id) if attempt.user_id else None
        to_email = user.email if user else attempt.guest_email
        to_name = (user.name or user.username) if user else (attempt.guest_name or "")

        if not to_email:
            results.append(SendResultEmailResultItem(attempt_id=attempt_id, sent=False, error="No email on file for this attempt"))
            continue

        placeholders = {
            "{{name}}": to_name or "",
            "{{quiz}}": quiz.title if quiz else "",
            "{{score}}": str(attempt.obtained_points if attempt.obtained_points is not None else attempt.score),
            "{{max_points}}": str(attempt.max_points or attempt.total_points or attempt.total),
            "{{percentage}}": str(round(attempt.percentage or 0, 2)),
            "{{passing_percentage}}": str(quiz.passing_percentage if quiz else ""),
            "{{status}}": "Pass" if attempt.passed else ("Fail" if attempt.passed is not None else "—"),
        }

        def _fill(template: str) -> str:
            out = template
            for token, value in placeholders.items():
                out = out.replace(token, value)
            return out

        subject = _fill(data.subject)
        body = _fill(data.body)
        html_body = "<div style='font-family: Arial, sans-serif; white-space: pre-wrap;'>" + body + "</div>"

        try:
            await run_in_threadpool(email_client.send_custom_email, to_email, subject, body, html_body, smtp_config)
            results.append(SendResultEmailResultItem(attempt_id=attempt_id, email=to_email, sent=True))
        except Exception as exc:
            logger.exception("Failed to send manual result email for attempt %s", attempt_id)
            results.append(SendResultEmailResultItem(attempt_id=attempt_id, email=to_email, sent=False, error=str(exc)))

    return SendResultEmailResponse(results=results)


@router.post("/attempts/create-guest-accounts", response_model=CreateGuestAccountsResponse)
async def create_guest_accounts(
    data: CreateGuestAccountsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Turn selected public-link/guest attempts (see QuizAttempt.guest_name /
    guest_email — attempts with no user_id) into real accounts. For each
    attempt: username = email, a random password is generated and emailed
    to the guest, and the attempt is linked to the new account (user_id set)
    so it shows up in their result history. If an account with that email
    already exists, the attempt is linked to it instead — no second account
    or password is created/sent for that one. One bad attempt/address never
    aborts the rest of the batch."""
    if not data.attempt_ids:
        raise HTTPException(400, "No attempts selected")

    smtp_config = await org_email.get_org_smtp_config(db, current_user.organization_id)

    # Only attempts on quizzes visible to this admin/manager -- see
    # send_result_email_batch above.
    attempts = (await db.execute(
        scope_owned(
            select(QuizAttempt)
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(QuizAttempt.id.in_(data.attempt_ids)),
            Quiz,
            current_user,
        )
    )).scalars().all()
    found_by_id = {a.id: a for a in attempts}

    results: List[CreateGuestAccountsResultItem] = []
    for attempt_id in data.attempt_ids:
        attempt = found_by_id.get(attempt_id)
        if not attempt:
            results.append(CreateGuestAccountsResultItem(attempt_id=attempt_id, error="Attempt not found"))
            continue
        if attempt.user_id:
            results.append(CreateGuestAccountsResultItem(attempt_id=attempt_id, error="Already tied to a registered account"))
            continue
        email = (attempt.guest_email or "").strip().lower()
        if not email:
            results.append(CreateGuestAccountsResultItem(attempt_id=attempt_id, error="No guest email on file for this attempt"))
            continue

        existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing:
            # Account already exists for this email — just link the
            # attempt to it, don't mint a new password / send an email.
            attempt.user_id = existing.id
            await db.commit()
            results.append(CreateGuestAccountsResultItem(
                attempt_id=attempt_id, email=email, username=existing.username,
                created=False, linked=True, email_sent=False,
            ))
            continue

        # username collision (email taken as someone else's username but not
        # their email) is astronomically unlikely given emails are unique,
        # but guard it anyway rather than letting IntegrityError bubble up.
        username_clash = (await db.execute(select(User).where(User.username == email))).scalar_one_or_none()
        if username_clash:
            results.append(CreateGuestAccountsResultItem(attempt_id=attempt_id, email=email, error="Username already in use"))
            continue

        password = secrets.token_urlsafe(9)  # ~12 chars, URL-safe
        user = User(
            name=(attempt.guest_name or email).strip(),
            username=email,
            email=email,
            hashed_password=hash_password(password),
            is_admin=False,
        )
        db.add(user)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            results.append(CreateGuestAccountsResultItem(attempt_id=attempt_id, email=email, error="Account with this email already exists"))
            continue
        await db.refresh(user)

        attempt.user_id = user.id
        await db.commit()

        email_sent = False
        error = None
        if not email_client.is_configured(smtp_config):
            error = "Account created, but SMTP is not configured — credentials were not emailed"
        else:
            try:
                await run_in_threadpool(
                    email_client.send_account_credentials_email,
                    email, attempt.guest_name or "", email, password,
                    smtp_config=smtp_config,
                )
                email_sent = True
            except Exception as exc:
                logger.exception("Failed to send account-credentials email for attempt %s", attempt_id)
                error = f"Account created, but credentials email failed to send: {exc}"

        results.append(CreateGuestAccountsResultItem(
            attempt_id=attempt_id, email=email, username=email,
            created=True, linked=True, email_sent=email_sent, error=error,
        ))

    return CreateGuestAccountsResponse(results=results)


@router.get("/live", response_model=List[AttemptOut])
async def live_attempts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    """Currently in-progress attempts (started, not yet submitted, quiz not
    ended). Lets the Live Monitor show who's attending right now on load /
    reconnect, instead of only reacting to events broadcast during the
    current browser session."""
    now = now_ist()
    result = await db.execute(
        scope_owned(
            select(QuizAttempt)
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(
                QuizAttempt.submitted == False,
                or_(Quiz.scheduled_end.is_(None), Quiz.scheduled_end >= now),
            )
            .order_by(QuizAttempt.started_at.desc()),
            Quiz,
            current_user,
            scope,
        )
    )
    attempts = result.scalars().all()
    quiz_ids = {a.quiz_id for a in attempts}
    user_ids = {a.user_id for a in attempts if a.user_id is not None}
    quizzes = {quiz.id: quiz for quiz in (await db.execute(select(Quiz).where(Quiz.id.in_(quiz_ids)))).scalars().all()} if quiz_ids else {}
    users = {user.id: user for user in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()} if user_ids else {}

    enriched = []
    for a in attempts:
        quiz = quizzes.get(a.quiz_id)
        user = users.get(a.user_id)
        enriched.append(AttemptOut(
            id=a.id, quiz_id=a.quiz_id, user_id=a.user_id,
            score=a.score, total=a.total, submitted=a.submitted,
            started_at=a.started_at, submitted_at=a.submitted_at,
            quiz_title=quiz.title if quiz else None,
            difficulty=quiz.difficulty.value if quiz else None,
            user=UserOut.model_validate(user) if user else None,
            guest_name=a.guest_name, guest_email=a.guest_email,
        ))
    return enriched


# ── Quiz CRUD ─────────────────────────────────────────────
@router.post("/quizzes", response_model=QuizOut, status_code=201)
async def create_quiz(data: QuizCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    validate_quiz_configuration(data)
    quiz = Quiz(owner_id=current_user.id, organization_id=current_user.organization_id, **data.model_dump())
    db.add(quiz)
    await db.commit()
    await db.refresh(quiz)
    if quiz.status == "ready":
        # Created already-published (no draft step) -- notify students
        # immediately. No assignments can exist yet at this point, so this
        # only reaches every non-admin user (group_ids=None with nothing
        # assigned resolves to "no restriction" inside the helper).
        await _notify_quiz_available(db, quiz)
    quiz.question_count = 0
    return quiz


@router.get("/quizzes", response_model=List[QuizOut])
async def list_quizzes(
    difficulty: Optional[str] = None,
    subject: Optional[str] = None,
    quiz_type: Optional[str] = None,
    audience: Optional[str] = None,
    exam_id: Optional[int] = None,
    exam_subject_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    """`audience` / `exam_id` / `exam_subject_id` back the Super Admin's
    exam-catalog view: the practice tests attached to one exam are just
    ordinary quizzes with audience == 'public_catalog' and an exam tag
    (see app/models/quiz.py and app/routers/exams.py), so they're listed
    through this same endpoint rather than a parallel catalog-only one."""
    q = scope_owned(select(Quiz), Quiz, current_user, scope)
    if difficulty:
        q = q.where(Quiz.difficulty == difficulty)
    if subject:
        q = q.where(Quiz.subject == subject)
    if quiz_type:
        q = q.where(Quiz.quiz_type == quiz_type)
    if audience:
        q = q.where(Quiz.audience == audience)
    if exam_id is not None:
        q = q.where(Quiz.exam_id == exam_id)
    if exam_subject_id is not None:
        q = q.where(Quiz.exam_subject_id == exam_subject_id)
    result = await db.execute(q)
    quizzes = result.scalars().all()
    for quiz in quizzes:
        quiz.question_count = await question_bank.count_quiz_questions(db, quiz.id)
    return quizzes


@router.get("/quizzes/{quiz_id}", response_model=AdminQuizDetail)
async def get_quiz(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user)
):
    result = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    quiz = result.scalar_one_or_none()

    if not quiz:
        raise HTTPException(404, "Quiz not found")

    # Quiz.questions (the ORM relationship) only reflects *home* questions
    # (Question.quiz_id == this quiz) -- it misses anything linked in from
    # the Question Bank, so this goes through the QuizQuestion-backed
    # helper instead (see app/services/question_bank.py). Built field by
    # field (not AdminQuizDetail.model_validate(quiz) / quiz.questions = ...)
    # for two reasons: model_validate would touch the lazy Quiz.questions
    # relationship outside an await context (MissingGreenlet, same issue
    # noted in app/routers/public.py), and assigning into quiz.questions
    # directly would rewrite the FK ('home' quiz) of every question passed in.
    questions = await question_bank.list_quiz_questions(db, quiz_id)
    quiz_fields = {
        column.name: getattr(quiz, column.name)
        for column in Quiz.__table__.columns
    }
    return AdminQuizDetail(**quiz_fields, question_count=len(questions), questions=questions, proctoring=quiz.proctoring, device_restriction=quiz.device_restriction)


@router.put("/quizzes/{quiz_id}", response_model=QuizOut)
async def update_quiz(quiz_id: int, data: QuizUpdate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    previous_status = quiz.status
    previous_scheduled_start = quiz.scheduled_start
    # Validate the merged configuration so a partial update cannot create an
    # invalid start/end window or unsupported live/scoring setting.
    merged = QuizCreate.model_validate({
        **{column.name: getattr(quiz, column.name) for column in Quiz.__table__.columns},
        **data.model_dump(exclude_none=True),
    })
    validate_quiz_configuration(merged)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(quiz, field, value)
    # A rescheduled start time invalidates any earlier "reminder already
    # sent" bookkeeping -- otherwise the reminder dispatcher (see
    # _reminder_dispatcher in app/main.py) would stay silent forever for
    # the new start time just because a reminder went out for the old one.
    if data.scheduled_start is not None and data.scheduled_start != previous_scheduled_start:
        quiz.reminder_sent_at = None
    await db.commit()
    await db.refresh(quiz)
    if quiz.status == "ready" and previous_status != "ready":
        # Just became available (draft -> ready, or back from ended/archived).
        # group_ids=None makes the helper look up whichever group(s) are
        # currently assigned -- notifying only them, or everyone if none.
        await _notify_quiz_available(db, quiz)
    quiz.question_count = await question_bank.count_quiz_questions(db, quiz_id)
    return quiz


@router.delete("/quizzes/{quiz_id}", status_code=204)
async def delete_quiz(quiz_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    # Questions no longer live and die with their quiz (a question can be
    # linked into other quizzes too via QuizQuestion -- see
    # app/services/question_bank.py). For each question whose *home* is
    # this quiz: if it's still linked into some other quiz, keep it in the
    # bank and just clear its home; if this was the only place it was ever
    # used, delete it too, matching the old single-quiz-question behaviour.
    home_questions = (await db.execute(select(Question).where(Question.quiz_id == quiz_id))).scalars().all()
    for question in home_questions:
        other_links = (await db.execute(
            select(func.count(QuizQuestion.id)).where(
                QuizQuestion.question_id == question.id, QuizQuestion.quiz_id != quiz_id
            )
        )).scalar() or 0
        if other_links > 0:
            question.quiz_id = None
        else:
            await db.delete(question)
    await db.flush()
    # quiz_questions rows for this quiz are removed automatically (ON
    # DELETE CASCADE on quiz_id) once the quiz itself is deleted.
    await db.delete(quiz)
    await db.commit()


# ── Public link ───────────────────────────────────────────
async def _assign_public_slug(db: AsyncSession, quiz: Quiz) -> None:
    """Shared slug-generation used by both the single enable_public_link
    endpoint and the bulk action below -- keeps the collision-check/retry
    logic in exactly one place. Mutates quiz.public_slug in place; caller
    still owns the commit."""
    if quiz.public_slug:
        return
    for _attempt in range(5):
        candidate = secrets.token_urlsafe(8).replace("_", "").replace("-", "")[:10]
        exists = (await db.execute(select(Quiz.id).where(Quiz.public_slug == candidate))).scalar_one_or_none()
        if not exists:
            quiz.public_slug = candidate
            return
    raise HTTPException(500, "Could not generate a unique link, try again")


@router.post("/quizzes/{quiz_id}/public-link", response_model=PublicLinkOut)
async def enable_public_link(quiz_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    """Turn on the public shareable link. Generates a slug the first time;
    re-enabling after a prior disable reuses the existing slug."""
    result = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    await _assign_public_slug(db, quiz)
    quiz.is_public = True
    await db.commit()
    await db.refresh(quiz)
    return PublicLinkOut(is_public=quiz.is_public, public_slug=quiz.public_slug)


@router.delete("/quizzes/{quiz_id}/public-link", response_model=PublicLinkOut)
async def disable_public_link(quiz_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    quiz.is_public = False
    await db.commit()
    await db.refresh(quiz)
    return PublicLinkOut(is_public=quiz.is_public, public_slug=quiz.public_slug)


@router.post("/quizzes/bulk-public-link", response_model=BulkPublicLinkResponse)
async def bulk_enable_public_link(
    data: BulkPublicLinkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    """Turn on public links for many quizzes in one call -- the "generate a
    bulk link for every public-catalog exam quiz" action on Manage Quizzes.

    quiz_ids explicit -> only those (still scope_owned-checked, so an admin
    can't reach into another org's quiz by guessing an id).
    quiz_ids empty -> every audience == 'public_catalog' quiz visible to
    this caller (Super Admin sees the whole catalog; scope narrows it the
    same way GET /admin/quizzes does), regardless of current is_public
    state -- re-running is a no-op for quizzes that already have a link.
    """
    q = scope_owned(select(Quiz), Quiz, current_user, scope)
    if data.quiz_ids:
        q = q.where(Quiz.id.in_(data.quiz_ids))
    else:
        q = q.where(Quiz.audience == "public_catalog")
    quizzes = (await db.execute(q)).scalars().all()

    found_ids = {quiz.id for quiz in quizzes}
    results: List[BulkPublicLinkResultItem] = []
    for missing_id in data.quiz_ids:
        if missing_id not in found_ids:
            results.append(BulkPublicLinkResultItem(quiz_id=missing_id, title="", error="Quiz not found"))

    for quiz in quizzes:
        try:
            await _assign_public_slug(db, quiz)
            quiz.is_public = True
            results.append(BulkPublicLinkResultItem(
                quiz_id=quiz.id, title=quiz.title,
                is_public=True, public_slug=quiz.public_slug,
            ))
        except HTTPException as exc:
            results.append(BulkPublicLinkResultItem(
                quiz_id=quiz.id, title=quiz.title, error=str(exc.detail),
            ))

    await db.commit()
    succeeded = sum(1 for r in results if r.error is None)
    return BulkPublicLinkResponse(results=results, succeeded=succeeded, failed=len(results) - succeeded)


@router.post("/quizzes/{quiz_id}/send-link", response_model=SendQuizLinkResponse)
async def send_quiz_link(
    quiz_id: int,
    data: SendQuizLinkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Admin explicitly picks one or more students (checkboxes + "select
    all" in the frontend) and emails each of them a direct link to take
    this quiz right now -- independent of the automatic notify-on-publish
    email (_notify_quiz_available) and the automatic 1-hour-before-start
    reminder (_reminder_dispatcher in app/main.py), both of which follow
    the quiz's audience/assignment rules rather than an arbitrary admin
    pick. One bad recipient/address never aborts the rest of the batch.
    """
    if not data.user_ids:
        raise HTTPException(400, "No students selected")
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")

    smtp_config = await org_email.get_org_smtp_config(db, current_user.organization_id)
    if not email_client.is_configured(smtp_config):
        raise HTTPException(400, "SMTP is not configured on the server")

    # Only students actually visible to this admin/manager -- otherwise a
    # Manager could pass arbitrary user_ids and email students outside
    # their scope (see scope_students()/scope_owned() in
    # app/services/rbac.py, same pattern as list_users above).
    if current_user.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        visible_q = scope_students(select(User), current_user)
    else:
        owned_student_ids = (
            select(GroupMember.student_id)
            .join(Group, Group.id == GroupMember.group_id)
            .where(Group.owner_id == current_user.id)
            .union(
                select(TestAssignment.student_id)
                .where(TestAssignment.owner_id == current_user.id, TestAssignment.student_id.isnot(None)),
                select(QuizAttempt.user_id)
                .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
                .where(Quiz.owner_id == current_user.id, QuizAttempt.user_id.isnot(None)),
                select(User.id).where(User.created_by_id == current_user.id),
            )
        )
        visible_q = select(User).where(User.id.in_(owned_student_ids))
    visible_users = (await db.execute(visible_q.where(User.id.in_(data.user_ids)))).scalars().all()
    found_by_id = {u.id: u for u in visible_users}

    link = _quiz_link(quiz.id)
    results: List[SendQuizLinkResultItem] = []
    for user_id in data.user_ids:
        student = found_by_id.get(user_id)
        if not student:
            results.append(SendQuizLinkResultItem(user_id=user_id, sent=False, error="Student not found or not visible to you"))
            continue
        if not student.email:
            results.append(SendQuizLinkResultItem(user_id=user_id, sent=False, error="No email on file for this student"))
            continue
        try:
            subject, text_body, html_body = await email_templates.render_template(
                db, current_user.organization_id, "quiz_invite",
                email_templates.quiz_invite_context(
                    student.name or student.username, quiz.title, link,
                    scheduled_start=quiz.scheduled_start, duration_minutes=quiz.duration_minutes,
                    reminder=False,
                ),
            )
            await run_in_threadpool(
                email_client.send_custom_email,
                student.email, subject, text_body, html_body, smtp_config,
            )
            results.append(SendQuizLinkResultItem(user_id=user_id, email=student.email, sent=True))
        except Exception as exc:
            logger.exception("Failed to send quiz-link email to %s for quiz %s", student.email, quiz_id)
            results.append(SendQuizLinkResultItem(user_id=user_id, email=student.email, sent=False, error=str(exc)))

    return SendQuizLinkResponse(results=results)


# ── Question CRUD ─────────────────────────────────────────
@router.post("/quizzes/{quiz_id}/questions", response_model=QuestionOutWithAnswer, status_code=201)
async def add_question(quiz_id: int, data: QuestionCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Quiz not found")
    if not data.text.strip():
        raise HTTPException(400, "Question text is required")
    # Delegates to the per-type validator registry (see
    # app/services/question_types.py) so adding a new question type later
    # doesn't require touching this route.
    validate_question_data(data)
    q = Question(quiz_id=quiz_id, owner_id=current_user.id, organization_id=current_user.organization_id, **data.model_dump())
    db.add(q)
    await db.flush()
    # Display order for this quiz lives on the QuizQuestion link, not on
    # Question.order_index (see app/services/question_bank.py) -- a new
    # question is appended to the end by default.
    await question_bank.link_question_to_quiz(db, quiz_id, q.id)
    await db.commit()
    await db.refresh(q)
    return q


@router.put("/questions/{question_id}", response_model=QuestionOutWithAnswer)
async def update_question(question_id: int, data: QuestionCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(scope_owned(select(Question).where(Question.id == question_id), Question, current_user))
    q = result.scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    if not data.text.strip():
        raise HTTPException(400, "Question text is required")
    validate_question_data(data)
    for field, value in data.model_dump().items():
        setattr(q, field, value)
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(question_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    """Hard-deletes the question from the bank entirely -- removes it from
    every quiz it's linked into (quiz_questions rows cascade via ON DELETE
    CASCADE), not just one. Use DELETE .../link below to detach a question
    from a single quiz without deleting it from the bank."""
    result = await db.execute(scope_owned(select(Question).where(Question.id == question_id), Question, current_user))
    q = result.scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    await db.delete(q)
    await db.commit()


@router.post("/questions/bulk-delete", response_model=BulkDeleteQuestionsResponse)
async def bulk_delete_questions(
    data: BulkDeleteQuestionsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Delete many bank questions in one request (Question Bank's "select
    multiple -> Delete Selected"), instead of the frontend firing one
    DELETE per question. Same hard-delete semantics as the single-question
    route above -- removes each question from the bank entirely, including
    every quiz it's linked into (quiz_questions cascades). Scoped to the
    current admin's own questions, same as every other route here; any id
    in the request that doesn't exist or isn't owned by this admin is
    reported back in `not_found` rather than failing the whole batch."""
    if not data.question_ids:
        raise HTTPException(400, "No questions selected")
    unique_ids = list(dict.fromkeys(data.question_ids))
    result = await db.execute(
        scope_owned(select(Question).where(Question.id.in_(unique_ids)), Question, current_user)
    )
    questions = result.scalars().all()
    found_ids = {q.id for q in questions}
    not_found = [qid for qid in unique_ids if qid not in found_ids]
    for q in questions:
        await db.delete(q)
    await db.commit()
    return BulkDeleteQuestionsResponse(deleted=len(questions), not_found=not_found)


# ── Question ordering ────────────────────────────────────
@router.put("/quizzes/{quiz_id}/questions/reorder", response_model=List[QuestionOutWithAnswer])
async def reorder_quiz_questions(
    quiz_id: int,
    data: QuestionReorderRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Persist the admin's drag-and-drop question order for this quiz.
    `question_ids` must be exactly this quiz's existing question ids, in
    the desired order — each gets order_index = its position in the list.
    Everywhere questions are listed for a quiz (question bank, quiz
    taking, grading, analytics) now orders by (order_index, id)."""
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    try:
        await question_bank.reorder_quiz_questions(db, quiz_id, data.question_ids)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await db.commit()
    return await question_bank.list_quiz_questions(db, quiz_id)


# ── Question Bank (cross-quiz) ────────────────────────────
# Lets a question created for one quiz be reused in others without
# duplicating it -- see QuizQuestion in app/models/quiz.py and
# app/services/question_bank.py.

@router.get("/question-bank", response_model=List[QuestionOutWithAnswer])
async def list_question_bank(
    search: Optional[str] = None,
    category: Optional[str] = None,
    question_type: Optional[str] = None,
    difficulty: Optional[str] = None,
    is_active: Optional[bool] = None,
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    """Every question in the bank (across all quizzes), independent of any
    one quiz -- backs the Question Bank page's table/search/filters.

    Defaults to status="approved" only (see Question.status in
    app/models/quiz.py) so a question generated by the AI Question
    Generator (app/routers/ai_admin.py) that hasn't been reviewed yet
    can't be picked up here and added to a quiz. Pass status=draft (or
    any other value) explicitly to see other states; every question
    created through the existing manual/CSV paths is already
    status="approved", so this changes nothing for them."""
    q = scope_owned(select(Question), Question, current_user, scope)
    q = q.where(Question.status == (status or "approved"))
    if search:
        q = q.where(Question.text.ilike(f"%{search}%"))
    if category:
        q = q.where(Question.category == category)
    if question_type:
        q = q.where(Question.question_type == question_type)
    if difficulty:
        q = q.where(Question.difficulty == difficulty)
    if is_active is not None:
        q = q.where(Question.is_active == is_active)
    q = q.order_by(Question.id.desc()).offset(offset).limit(limit)
    result = await db.execute(q)
    return result.scalars().all()


@router.post("/question-bank/questions", response_model=QuestionOutWithAnswer, status_code=201)
async def create_bank_question(
    data: QuestionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Create a question directly in the bank, with no quiz attached --
    backs "+ Add Question" on the Question Bank page. Mirrors POST
    /quizzes/{quiz_id}/questions but skips the QuizQuestion link step
    entirely (there's no quiz to link to yet); the question shows up in
    the bank via owner_id alone and can be added to any quiz later
    through the link endpoints below."""
    if not data.text.strip():
        raise HTTPException(400, "Question text is required")
    validate_question_data(data)
    q = Question(quiz_id=None, owner_id=current_user.id, organization_id=current_user.organization_id, **data.model_dump())
    db.add(q)
    await db.commit()
    await db.refresh(q)
    return q


@router.post("/quizzes/{quiz_id}/questions/{question_id}/link", response_model=List[QuestionOutWithAnswer])
async def add_bank_question_to_quiz(
    quiz_id: int,
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Add an existing bank question to this quiz (Test Editor's "Add from
    Question Bank"). Idempotent -- linking an already-linked question is a
    no-op. Returns the quiz's full updated question list."""
    if not (await db.execute(scope_owned(select(Quiz.id).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none():
        raise HTTPException(404, "Quiz not found")
    if not (await db.execute(scope_owned(select(Question.id).where(Question.id == question_id), Question, current_user))).scalar_one_or_none():
        raise HTTPException(404, "Question not found")
    await question_bank.link_question_to_quiz(db, quiz_id, question_id)
    await db.commit()
    return await question_bank.list_quiz_questions(db, quiz_id)


@router.delete("/quizzes/{quiz_id}/questions/{question_id}/link", response_model=List[QuestionOutWithAnswer])
async def remove_bank_question_from_quiz(
    quiz_id: int,
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Remove a question from this quiz (Test Editor's "Remove") without
    deleting it from the bank or any other quiz it's linked into. Use
    DELETE /admin/questions/{id} instead to delete it entirely."""
    if not (await db.execute(scope_owned(select(Quiz.id).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none():
        raise HTTPException(404, "Quiz not found")
    await question_bank.unlink_question_from_quiz(db, quiz_id, question_id)
    await db.commit()
    return await question_bank.list_quiz_questions(db, quiz_id)


# ── Question / option images ─────────────────────────────
# Deliberately separate from the question CRUD endpoints above (POST
# .../questions, PUT /questions/{id}) — mirrors how User.profile_url is
# uploaded via its own endpoint (POST /auth/profile-picture) instead of
# through PUT-style user-data updates. A new question is created via the
# normal JSON endpoint first (without any image), then, if the admin
# picked image files, the frontend calls these endpoints with the new
# question's id — see QuestionEditor.jsx / AdminQuizzes.jsx.

@router.post("/questions/{question_id}/image", response_model=QuestionOutWithAnswer)
async def upload_question_image(
    question_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = (await db.execute(scope_owned(select(Question).where(Question.id == question_id), Question, current_user))).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    contents = await _read_validated_image(file)
    try:
        url = imagekit_client.upload_question_image(contents, file.filename or "question.jpg", q.quiz_id, q.id)
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    q.image_url = url
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/questions/{question_id}/image", response_model=QuestionOutWithAnswer)
async def remove_question_image(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = (await db.execute(scope_owned(select(Question).where(Question.id == question_id), Question, current_user))).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    q.image_url = None
    await db.commit()
    await db.refresh(q)
    return q


@router.post("/questions/{question_id}/options/{option_index}/image", response_model=QuestionOutWithAnswer)
async def upload_option_image(
    question_id: int,
    option_index: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = (await db.execute(scope_owned(select(Question).where(Question.id == question_id), Question, current_user))).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    if option_index < 0 or option_index >= len(q.options or []):
        raise HTTPException(400, "option_index is out of range for this question's options")
    contents = await _read_validated_image(file)
    try:
        url = imagekit_client.upload_option_image(contents, file.filename or "option.jpg", q.quiz_id, q.id, option_index)
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    images = list(q.option_images or [])
    while len(images) <= option_index:
        images.append(None)
    images[option_index] = url
    q.option_images = images
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/questions/{question_id}/options/{option_index}/image", response_model=QuestionOutWithAnswer)
async def remove_option_image(
    question_id: int,
    option_index: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = (await db.execute(scope_owned(select(Question).where(Question.id == question_id), Question, current_user))).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found")
    images = list(q.option_images or [])
    if 0 <= option_index < len(images):
        images[option_index] = None
        q.option_images = images
        await db.commit()
        await db.refresh(q)
    return q


@router.get("/quizzes/{quiz_id}/questions", response_model=List[QuestionOutWithAnswer])
async def list_quiz_questions(
    quiz_id: int,
    category: Optional[str] = None,
    difficulty: Optional[str] = None,
    question_type: Optional[str] = None,
    is_active: Optional[bool] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Question bank view for one quiz, with the filters a teacher needs
    when a quiz has grown to dozens of questions (by category/difficulty/
    type/active status). AdminQuizDetail's `questions` list has no
    filtering, so this exists alongside it rather than replacing it."""
    if not (await db.execute(scope_owned(select(Quiz.id).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none():
        raise HTTPException(404, "Quiz not found")
    return await question_bank.list_quiz_questions(
        db, quiz_id, category=category, difficulty=difficulty,
        question_type=question_type, is_active=is_active,
    )


QUESTION_IMPORT_HEADERS = [
    "question", "question_type", "option_a", "option_b", "option_c", "option_d",
    "correct_answer", "match_pairs", "points", "negative_marks", "category", "difficulty", "explanation","tags"
]


@router.get("/quizzes/{quiz_id}/questions/import-template")
async def download_question_import_template(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Downloadable CSV template for POST .../questions/import-csv below --
    correct headers plus one example row per supported question type, so
    an admin building a file from scratch can see the shape each type
    expects (option_a-d + correct_answer as an option index/letter for
    multiple_choice; True/False for true_false; pipe-separated indices
    for multiple_select; pipe-separated accepted answers for short_answer;
    match_pairs as pipe-separated "term:definition" pairs for matching;
    essay needs neither options nor correct_answer)."""
    if not (await db.execute(scope_owned(select(Quiz.id).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none():
        raise HTTPException(404, "Quiz not found")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(QUESTION_IMPORT_HEADERS)
    writer.writerow(["What is 2 + 2?", "multiple_choice", "3", "4", "5", "6", "B", "", "1", "0", "Math", "easy", "Basic addition","unit1"])
    writer.writerow(["The sky is blue.", "true_false", "", "", "", "", "True", "", "1", "0", "Science", "easy", "","unit1"])
    writer.writerow(["Which of these are prime numbers?", "multiple_select", "2", "3", "4", "5", "0|1|3", "", "2", "0", "Math", "medium", "4 is not prime","unit1"])
    writer.writerow(["What is the capital of France?", "short_answer", "", "", "", "", "Paris|paris", "", "1", "0", "Geography", "easy", "","unit1"])
    writer.writerow(["Describe your favorite algorithm and why.", "essay", "", "", "", "", "", "", "5", "0", "CS", "hard", "","unit1"])
    writer.writerow(["Match each tool to its category.", "matching", "", "", "", "", "", "Python:Language|Git:Version Control|Docker:Container", "3", "0", "CS", "medium", "","unit1"])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="question_import_template.csv"'},
    )


@router.post("/quizzes/{quiz_id}/questions/import-csv")
async def import_quiz_questions_csv(
    quiz_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
   
    quiz = (await db.execute(
        scope_owned(select(Quiz).where(Quiz.id == quiz_id, Quiz.status != "archived"), Quiz, current_user)
    )).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    reader = await _read_tabular_upload(file)
    base_required = {"question", "question_type", "points"}
    errors = []
    rows = []
    for idx, row in enumerate(reader, start=2):
        missing = [field for field in base_required if not str(row.get(field, "")).strip()]
        if missing:
            errors.append(_row_error(idx, f"Missing required fields: {', '.join(missing)}"))
            continue
        try:
            rows.append(_build_question_from_row(row))
        except Exception as exc:
            errors.append(_row_error(idx, str(exc)))

    if errors:
        return {"inserted": 0, "errors": errors}

    created = []
    for data in rows:
        q = Question(quiz_id=quiz_id, owner_id=current_user.id, organization_id=current_user.organization_id, **data.model_dump())
        db.add(q)
        await db.flush()
        await question_bank.link_question_to_quiz(db, quiz_id, q.id)
        created.append(q)
    await db.commit()
    return {"inserted": len(created), "errors": []}


@router.get("/question-bank/import-template")
async def download_bank_question_import_template(_=Depends(get_admin_user)):
    """Same template/shape as download_question_import_template above, for
    bulk-importing straight into the bank with no quiz attached."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(QUESTION_IMPORT_HEADERS)
    writer.writerow(["What is 2 + 2?", "multiple_choice", "3", "4", "5", "6", "B", "", "1", "0", "Math", "easy", "Basic addition","unit1"])
    writer.writerow(["The sky is blue.", "true_false", "", "", "", "", "True", "", "1", "0", "Science", "easy", "","unit1"])
    writer.writerow(["Which of these are prime numbers?", "multiple_select", "2", "3", "4", "5", "0|1|3", "", "2", "0", "Math", "medium", "4 is not prime","unit1"])
    writer.writerow(["What is the capital of France?", "short_answer", "", "", "", "", "Paris|paris", "", "1", "0", "Geography", "easy", "","unit1"])
    writer.writerow(["Describe your favorite algorithm and why.", "essay", "", "", "", "", "", "", "5", "0", "CS", "hard", "","unit1"])
    writer.writerow(["Match each tool to its category.", "matching", "", "", "", "", "", "Python:Language|Git:Version Control|Docker:Container", "3", "0", "CS", "medium", "","unit1"])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="question_import_template.csv"'},
    )


@router.post("/question-bank/import-csv")
async def import_bank_questions_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Bulk-create questions straight into the bank (no quiz attached) --
    same CSV shape/validation as import_quiz_questions_csv above, minus
    the QuizQuestion link step. Nothing is created unless every row in
    the file is clean."""
    reader = await _read_tabular_upload(file)
    base_required = {"question", "question_type", "points"}
    errors = []
    rows = []
    for idx, row in enumerate(reader, start=2):
        missing = [field for field in base_required if not str(row.get(field, "")).strip()]
        if missing:
            errors.append(_row_error(idx, f"Missing required fields: {', '.join(missing)}"))
            continue
        try:
            rows.append(_build_question_from_row(row))
        except Exception as exc:
            errors.append(_row_error(idx, str(exc)))

    if errors:
        return {"inserted": 0, "errors": errors}

    created = []
    for data in rows:
        q = Question(quiz_id=None, owner_id=current_user.id, organization_id=current_user.organization_id, **data.model_dump())
        db.add(q)
        created.append(q)
    await db.commit()
    return {"inserted": len(created), "errors": []}


# ── Attempt monitoring ────────────────────────────────────
@router.get("/attempts/{attempt_id}/activity", response_model=List[AttemptActivityOut])
async def attempt_activity(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    owned_attempt = (await db.execute(
        scope_owned(
            select(QuizAttempt.id).join(Quiz, Quiz.id == QuizAttempt.quiz_id).where(QuizAttempt.id == attempt_id),
            Quiz,
            current_user,
        )
    )).scalar_one_or_none()
    if not owned_attempt:
        raise HTTPException(404, "Attempt not found")
    events = (await db.execute(
        select(AttemptActivity)
        .where(AttemptActivity.attempt_id == attempt_id)
        .order_by(AttemptActivity.created_at)
    )).scalars().all()
    return [AttemptActivityOut(
        id=event.id,
        attempt_id=event.attempt_id,
        event_type=event.event_type,
        metadata=event.metadata_json,
        created_at=event.created_at,
        risk_weight=weight_for(event.event_type),
    ) for event in events]


@router.get("/quizzes/{quiz_id}/attempts", response_model=List[AttemptOut])
async def quiz_attempts(quiz_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    quiz_r = await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))
    quiz = quiz_r.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    result = await db.execute(select(QuizAttempt).where(QuizAttempt.quiz_id == quiz_id))
    attempts = result.scalars().all()
    enriched = []
    for a in attempts:
        user_r = await db.execute(select(User).where(User.id == a.user_id))
        user = user_r.scalar_one_or_none()
        enriched.append(AttemptOut(
            id=a.id, quiz_id=a.quiz_id, user_id=a.user_id,
            score=a.score, total=a.total, submitted=a.submitted,
            started_at=a.started_at, submitted_at=a.submitted_at,
            quiz_title=quiz.title if quiz else None,
            difficulty=quiz.difficulty.value if quiz else None,
            user=UserOut.model_validate(user) if user else None,
            guest_name=a.guest_name, guest_email=a.guest_email,
        ))
    return enriched


# ── Manual grading (essay / free-response questions) ────────────────────────
# Closes the Grading Pending → Graded loop: an attempt lands on
# "grading_pending" the moment it's finalized (submitted / auto_submitted /
# expired) with at least one answered essay question. These two routes are
# the only way out of that state.

@router.get("/grading-queue", response_model=List[AttemptOut])
async def grading_queue(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
    scope: PlatformScope = Depends(),
):
    """Every attempt currently awaiting manual grading, across the current admin's quizzes."""
    result = await db.execute(
        scope_owned(
            select(QuizAttempt)
            .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(QuizAttempt.status == "grading_pending")
            .order_by(QuizAttempt.submitted_at.asc()),
            Quiz,
            current_user,
            scope,
        )
    )
    attempts = result.scalars().all()
    enriched = []
    for a in attempts:
        quiz_r = await db.execute(select(Quiz).where(Quiz.id == a.quiz_id))
        quiz = quiz_r.scalar_one_or_none()
        user_r = await db.execute(select(User).where(User.id == a.user_id))
        user = user_r.scalar_one_or_none()
        enriched.append(AttemptOut(
            id=a.id, quiz_id=a.quiz_id, user_id=a.user_id,
            score=a.score, total=a.total, submitted=a.submitted,
            started_at=a.started_at, submitted_at=a.submitted_at,
            quiz_title=quiz.title if quiz else None,
            difficulty=quiz.difficulty.value if quiz else None,
            user=UserOut.model_validate(user) if user else None,
            guest_name=a.guest_name, guest_email=a.guest_email,
            status=a.status, percentage=a.percentage, total_points=a.total_points,
            time_spent_seconds=a.time_spent_seconds, attempt_number=a.attempt_number,
            passed=a.passed, auto_submitted=a.auto_submitted,
        ))
    return enriched


@router.get("/attempts/{attempt_id}/grade", response_model=AttemptGradingOut)
async def get_gradable_answers(attempt_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == attempt_id))).scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Attempt not found")
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == attempt.quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Attempt not found")
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)
    user = (await db.execute(select(User).where(User.id == attempt.user_id))).scalar_one_or_none() if attempt.user_id else None

    answers = attempt.answers or {}
    grades = attempt.manual_grades or {}
    times = attempt.question_times or {}
    items = []
    for q in questions:
        given = answers.get(str(q.id))
        existing = grades.get(str(q.id)) or {}
        auto_grader = q.question_type != "essay"
        correct_answer = None
        if q.question_type in ("multiple_choice", "true_false"):
            correct_answer = q.correct_option
        elif q.question_type == "multiple_select":
            correct_answer = q.correct_options or []
        elif q.question_type == "short_answer":
            correct_answer = q.expected_answers or []
        elif q.question_type == "matching":
            correct_answer = (q.matching_data or {}).get("correct_mapping") or {}
        items.append(GradableAnswerOut(
            question_id=q.id,
            text=q.text,
            question_type=q.question_type,
            points=q.points,
            student_answer=given,
            correct_answer=correct_answer,
            is_auto_graded=auto_grader,
            given_answer=given if q.question_type == "essay" else None,
            current_points=existing.get("points"),
            current_feedback=existing.get("feedback"),
            time_seconds=times.get(str(q.id)),
        ))

    return AttemptGradingOut(
        attempt_id=attempt.id,
        quiz_title=quiz.title if quiz else "",
        student=user.username if user else attempt.guest_name,
        status=attempt.status,
        items=items,
    )


@router.post("/attempts/{attempt_id}/grade/ai", response_model=AIGradeResponseOut)
async def ai_grade_attempt(
    attempt_id: int,
    data: AIGradeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """AI-assisted grading suggestions for this attempt's essay answers --
    the "AI Grade" button in the Grading Queue UI. Purely advisory: returns
    a suggested points + reasoning per answered essay question for the
    admin to review/edit, and saves nothing itself. The admin still saves
    through the existing POST /attempts/{attempt_id}/grade route above,
    exactly like a fully-manual grade -- the AI suggestion just pre-fills
    the form.

    `data.leniency` ("liberal" / "strict" / "hard") controls how generously
    Gemini scores partial/incomplete answers -- see LENIENCY_INSTRUCTIONS in
    app/services/ai_grading.py for exactly what each level asks for.
    """
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == attempt_id))).scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Attempt not found")
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == attempt.quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Attempt not found")
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)
    essay_questions = [q for q in questions if q.question_type == "essay"]
    if not essay_questions:
        raise HTTPException(400, "This attempt has no essay questions to grade")

    answers = attempt.answers or {}
    items = []
    for q in essay_questions:
        given = answers.get(str(q.id))
        if given in (None, ""):
            continue
        items.append({
            "question_id": q.id,
            "question_text": q.text,
            # Essay questions store their reference/model answer in
            # `explanation` -- see _raw_to_question_create in
            # app/services/ai_question_generator.py, which stamps the
            # generator's "model_answer" field there for exactly this type.
            "model_answer": q.explanation,
            "student_answer": given,
            "max_points": q.points,
        })
    if not items:
        raise HTTPException(400, "No answered essay questions to grade")

    try:
        suggestions = await grade_essay_answers_with_ai(items, data.leniency)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))

    return AIGradeResponseOut(items=[AIGradeSuggestionOut(**s) for s in suggestions])


@router.get("/attempts/{attempt_id}/result", response_model=AttemptResult)
async def admin_attempt_result(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == attempt_id))).scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Attempt not found")
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == attempt.quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Attempt not found")
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)
    user = (await db.execute(select(User).where(User.id == attempt.user_id))).scalar_one_or_none() if attempt.user_id else None
    # Per-question correct/partial/wrong/skipped/pending status, same as
    # the student-facing result_detail() in app/routers/user.py -- this
    # was previously omitted here entirely, so the admin detail view had
    # no status to show and AnswerReview's own "✓ Correct"/"Your answer"
    # option-level markers were the only signal (nothing for skipped
    # questions, which show neither marker).
    raw_answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    answer_status = compute_answer_status(questions, raw_answers)
    return AttemptResult(
        **AttemptOut(
            id=attempt.id, quiz_id=attempt.quiz_id, user_id=attempt.user_id,
            score=attempt.score, total=attempt.total, submitted=attempt.submitted,
            started_at=attempt.started_at, submitted_at=attempt.submitted_at,
            quiz_title=quiz.title if quiz else None,
            difficulty=quiz.difficulty.value if quiz else None,
            user=UserOut.model_validate(user) if user else None,
            guest_name=attempt.guest_name, guest_email=attempt.guest_email,
            status=attempt.status, max_points=attempt.max_points, obtained_points=attempt.obtained_points,
            percentage=attempt.percentage, total_points=attempt.total_points,
            time_spent_seconds=attempt.time_spent_seconds, attempt_number=attempt.attempt_number,
            passed=attempt.passed, auto_submitted=attempt.auto_submitted,
            correct_answers=attempt.correct_answers, incorrect_answers=attempt.incorrect_answers,
            partial_answers=attempt.partial_answers, unanswered_questions=attempt.unanswered_questions,
            question_order=attempt.question_order or [], bookmarks=attempt.bookmarks or [],
            question_times=attempt.question_times or {},
        ).model_dump(),
        answers={str(k): v for k, v in (attempt.answers or {}).items()},
        questions=questions,
        essay_pending=0,
        answer_status=answer_status,
        show_answers=True,
    )


@router.get("/quizzes/{quiz_id}/analytics", response_model=QuizAnalyticsOut)
async def quiz_analytics(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")

    questions = await question_bank.list_quiz_questions(db, quiz_id)
    attempts = (await db.execute(
        select(QuizAttempt).where(QuizAttempt.quiz_id == quiz_id, QuizAttempt.submitted.is_(True))
    )).scalars().all()

    attempt_count = len(attempts)
    percentages = [float(a.percentage or 0) for a in attempts]
    times = [int(a.time_spent_seconds or 0) for a in attempts]
    passed = sum(1 for a in attempts if a.passed is True)
    failed = sum(1 for a in attempts if a.passed is False)
    test_summary = AnalyticsTestSummary(
        attempts=attempt_count,
        average_score=round(sum(percentages) / attempt_count, 2) if attempt_count else 0,
        highest_score=round(max(percentages), 2) if percentages else 0,
        lowest_score=round(min(percentages), 2) if percentages else 0,
        pass_percentage=round((passed / attempt_count) * 100, 2) if attempt_count else 0,
        failure_percentage=round((failed / attempt_count) * 100, 2) if attempt_count else 0,
        average_completion_time=round((sum(times) / attempt_count), 2) if attempt_count else 0,
    )

    question_stats = {}
    category_stats = {}
    for q in questions:
        question_stats[q.id] = {
            "question_id": q.id,
            "text": q.text,
            "question_type": q.question_type,
            "category": q.category,
            "attempts": 0,
            "correct": 0,
            "incorrect": 0,
            "partial": 0,
            "unanswered": 0,
            "earned": 0.0,
            "max_points": float(q.points or 0),
            "time_total": 0.0,
            "time_count": 0,
        }
        if q.category:
            category_stats.setdefault(q.category, {"category": q.category, "questions": 0, "earned": 0.0, "max_points": 0.0, "correct": 0})
            category_stats[q.category]["questions"] += 1
            category_stats[q.category]["max_points"] += float(q.points or 0)

    for attempt in attempts:
        answers = {int(k): v for k, v in (attempt.answers or {}).items()}
        times = attempt.question_times or {}
        for q in questions:
            stat = question_stats[q.id]
            given = answers.get(q.id)
            t = times.get(str(q.id))
            if t is not None:
                stat["time_total"] += float(t)
                stat["time_count"] += 1
            if q.question_type == "essay":
                if given in (None, ""):
                    stat["unanswered"] += 1
                else:
                    stat["attempts"] += 1
                continue
            stat["attempts"] += 1
            is_correct, points, _ = grade_question(q, given)
            stat["earned"] += float(points or 0)
            if given in (None, "", []):
                stat["unanswered"] += 1
            elif is_correct:
                stat["correct"] += 1
            elif points and float(points) > 0:
                stat["partial"] += 1
            else:
                stat["incorrect"] += 1
            if q.category:
                c = category_stats[q.category]
                c["earned"] += float(points or 0)
                if is_correct:
                    c["correct"] += 1

    question_analytics = []
    for q in questions:
        stat = question_stats[q.id]
        attempts_n = stat["attempts"] or attempt_count
        question_analytics.append(AnalyticsQuestionOut(
            question_id=q.id,
            text=q.text,
            question_type=q.question_type,
            category=q.category,
            attempts=attempts_n,
            correct_percentage=round((stat["correct"] / attempts_n) * 100, 2) if attempts_n else 0,
            incorrect_percentage=round((stat["incorrect"] / attempts_n) * 100, 2) if attempts_n else 0,
            partial_percentage=round((stat["partial"] / attempts_n) * 100, 2) if attempts_n else 0,
            unanswered_percentage=round((stat["unanswered"] / attempts_n) * 100, 2) if attempts_n else 0,
            average_time_seconds=round(stat["time_total"] / stat["time_count"], 2) if stat["time_count"] else 0,
        ))

    category_analytics = [
        AnalyticsCategoryOut(
            category=name,
            questions=data["questions"],
            # Both "earned" and "correct" accumulate across every attempt AND
            # every question in the category, so the denominator must scale
            # by attempt_count too -- otherwise these exceed 100% as soon as a
            # category has more than one attempt or more than one question
            # (e.g. 3 questions x 10 attempts all correct => 300%/1000%).
            average_score=round((data["earned"] / (data["max_points"] * attempt_count)) * 100, 2) if data["max_points"] and attempt_count else 0,
            correct_percentage=round((data["correct"] / (data["questions"] * attempt_count)) * 100, 2) if data["questions"] and attempt_count else 0,
        )
        for name, data in category_stats.items()
    ]
    difficult_questions = sorted(question_analytics, key=lambda item: item.correct_percentage)[:5]

    return QuizAnalyticsOut(
        quiz_id=quiz.id,
        quiz_title=quiz.title,
        test_summary=test_summary,
        question_analytics=question_analytics,
        category_analytics=category_analytics,
        difficult_questions=difficult_questions,
    )


@router.get("/quizzes/{quiz_id}/leaderboard", response_model=LeaderboardOut)
async def quiz_leaderboard(
    quiz_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Ranked, percentile-scored results for one quiz -- the entrance-exam
    style "you scored better than N% of test-takers" view. Ranked by best
    attempt per student (a retake never lets someone appear twice or bump
    their own earlier attempt out of the ranking); tied toppers all land
    on the 100th percentile. See app/services/percentile.py."""
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")

    attempts = (await db.execute(
        select(QuizAttempt).where(
            QuizAttempt.quiz_id == quiz_id,
            QuizAttempt.submitted.is_(True),
            QuizAttempt.status.in_(FINAL_STATUSES),
        )
    )).scalars().all()

    percentiles = await compute_quiz_percentiles(db, quiz_id, best_per_student=True)

    # Fold retakes down to each student's best attempt for the ranking
    # itself -- same policy compute_quiz_percentiles used to build the
    # population, so the rank numbers and percentiles agree with each other.
    best_by_key: dict = {}
    for a in attempts:
        key = a.user_id if a.user_id is not None else f"guest:{a.id}"
        if key not in best_by_key or float(a.percentage or 0) > float(best_by_key[key].percentage or 0):
            best_by_key[key] = a
    ranked = sorted(best_by_key.values(), key=lambda a: float(a.percentage or 0), reverse=True)

    user_ids = [a.user_id for a in ranked if a.user_id is not None]
    users_by_id = {}
    if user_ids:
        user_rows = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        users_by_id = {u.id: u for u in user_rows}

    entries = []
    for idx, attempt in enumerate(ranked, start=1):
        student = users_by_id.get(attempt.user_id) if attempt.user_id else None
        entries.append(LeaderboardEntryOut(
            rank=idx,
            attempt_id=attempt.id,
            user_id=attempt.user_id,
            student_name=(student.name or student.username) if student else None,
            guest_name=attempt.guest_name,
            percentage=float(attempt.percentage or 0),
            obtained_points=float(attempt.obtained_points or 0),
            max_points=float(attempt.max_points or 0),
            percentile=percentiles.get(attempt.id, 0),
            passed=attempt.passed,
            submitted_at=attempt.submitted_at,
        ))

    return LeaderboardOut(
        quiz_id=quiz.id,
        quiz_title=quiz.title,
        total_participants=len(entries),
        entries=entries,
    )


@router.post("/attempts/{attempt_id}/grade", response_model=AttemptOut)
async def grade_attempt(
    attempt_id: int,
    data: AttemptGradeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Record manual points for essay answers and finalize the attempt's
    score. Recomputes the percentage from every question (auto-graded +
    just-graded essays combined) rather than trusting any prior partial
    total, so re-grading is always safe to re-run."""
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == attempt_id))).scalar_one_or_none()
    if not attempt:
        raise HTTPException(404, "Attempt not found")
    if not attempt.submitted:
        raise HTTPException(400, "Attempt hasn't been submitted yet")
    quiz = (await db.execute(scope_owned(select(Quiz).where(Quiz.id == attempt.quiz_id), Quiz, current_user))).scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Attempt not found")
    questions = await question_bank.list_quiz_questions(db, attempt.quiz_id)
    essay_by_id = {q.id: q for q in questions if q.question_type == "essay"}

    manual_grades = dict(attempt.manual_grades or {})
    for g in data.grades:
        q = essay_by_id.get(g.question_id)
        if not q:
            raise HTTPException(400, f"Question {g.question_id} is not an essay question on this test")
        if g.points < 0 or g.points > q.points:
            raise HTTPException(400, f"points for question {g.question_id} must be between 0 and {q.points}")
        manual_grades[str(g.question_id)] = {"points": g.points, "feedback": g.feedback}
    attempt.manual_grades = manual_grades

    # Recompute the whole attempt: autograded points from score_attempt()
    # plus every essay's manual points (only counting essays that have
    # actually been graded so far — an attempt can be partially graded
    # across multiple visits to the queue).
    answers = {int(k): v for k, v in (attempt.answers or {}).items()}
    summary = score_attempt(questions, answers)
    essay_total_points = sum(q.points for q in essay_by_id.values())
    essay_earned = sum(
        (manual_grades.get(str(qid)) or {}).get("points", 0) for qid in essay_by_id
    )
    graded_essay_count = sum(1 for qid in essay_by_id if str(qid) in manual_grades)
    still_pending = sum(
        1 for qid, q in essay_by_id.items()
        if str(qid) not in manual_grades and (attempt.answers or {}).get(str(qid)) not in (None, "")
    )

    total_points = summary["max_points"] + essay_total_points
    attempt.score = summary["correct_answers"] + graded_essay_count
    attempt.max_points = total_points
    attempt.obtained_points = summary["earned_points"] + essay_earned
    attempt.total_points = total_points
    attempt.percentage = round(((summary["earned_points"] + essay_earned) / total_points * 100) if total_points else 0, 2)

    if still_pending:
        attempt.status = "grading_pending"
        attempt.passed = None
    else:
        attempt.status = "graded"
        attempt.passed = attempt.percentage >= (quiz.passing_percentage if quiz else 0)
    attempt.correct_answers = summary["correct_answers"]
    attempt.incorrect_answers = summary["incorrect_answers"]
    attempt.partial_answers = summary["partial_answers"]
    attempt.unanswered_questions = summary["unanswered_questions"]

    await db.commit()
    await db.refresh(attempt)

    if attempt.status == "graded":
        # Only now (not at submit time) does an essay-containing attempt
        # have a final score, so this is where its result email goes out.
        recipient_email = attempt.guest_email
        recipient_name = attempt.guest_name
        if attempt.user_id:
            grader_user = (await db.execute(select(User).where(User.id == attempt.user_id))).scalar_one_or_none()
            if grader_user:
                recipient_email = grader_user.email
                recipient_name = grader_user.name or grader_user.username
        await _maybe_email_result(db, quiz, attempt, recipient_email, recipient_name)

    quiz_title = quiz.title if quiz else None
    difficulty = quiz.difficulty.value if quiz else None
    return AttemptOut(
        id=attempt.id, quiz_id=attempt.quiz_id, user_id=attempt.user_id,
        score=attempt.score, total=attempt.total, submitted=attempt.submitted,
        started_at=attempt.started_at, submitted_at=attempt.submitted_at,
        quiz_title=quiz_title, difficulty=difficulty,
        guest_name=attempt.guest_name, guest_email=attempt.guest_email,
        status=attempt.status, percentage=attempt.percentage, total_points=attempt.total_points,
        time_spent_seconds=attempt.time_spent_seconds, attempt_number=attempt.attempt_number,
        passed=attempt.passed, auto_submitted=attempt.auto_submitted,
        question_order=attempt.question_order or [], bookmarks=attempt.bookmarks or [],
    )


# ── Question Sets (bank → non-overlapping exam sets) ────────────────────

@router.post("/question-sets/generate", response_model=GenerateSetsResponse)
async def generate_question_sets(
    payload: GenerateSetsRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    try:
        sets = await question_bank.generate_sets(
            db,
            owner_id=admin.id,
            organization_id=admin.organization_id,
            bank_category=payload.bank_category,
            rules=[rule.model_dump() for rule in payload.rules],
            num_sets=payload.num_sets,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return GenerateSetsResponse(
        batch_id=sets[0].batch_id if sets else "",
        sets=[QuestionSetOut.model_validate(s) for s in sets],
    )


@router.get("/question-sets", response_model=List[QuestionSetOut])
async def list_question_sets(
    batch_id: Optional[str] = None,
    bank_category: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    """Review a generation run before publishing any of its sets. Filter by
    batch_id (one generation run) and/or bank_category. Visibility follows
    scope_owned() (see app/services/rbac.py): an org Admin sees every set
    generated by any manager in their organization, a Manager only their
    own."""
    q = scope_owned(
        select(QuestionSet).options(selectinload(QuestionSet.items)),
        QuestionSet,
        admin,
    ).order_by(QuestionSet.batch_id, QuestionSet.set_number)
    if batch_id:
        q = q.where(QuestionSet.batch_id == batch_id)
    if bank_category:
        q = q.where(QuestionSet.bank_category == bank_category)
    sets = (await db.execute(q)).scalars().all()
    return [QuestionSetOut.model_validate(s) for s in sets]


@router.get("/question-sets/{set_id}", response_model=QuestionSetOut)
async def get_question_set(
    set_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    q = scope_owned(
        select(QuestionSet).options(selectinload(QuestionSet.items)).where(QuestionSet.id == set_id),
        QuestionSet,
        admin,
    )
    qset = (await db.execute(q)).scalar_one_or_none()
    if not qset:
        raise HTTPException(404, "Question set not found")
    return QuestionSetOut.model_validate(qset)


@router.post("/question-sets/{set_id}/publish", response_model=QuizOut)
async def publish_question_set(
    set_id: int,
    payload: PublishSetRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    """Turn a generated set into an actual, editable/schedulable Quiz. The
    quiz starts in 'draft' status like any other quiz -- use the normal
    PUT /admin/quizzes/{id} flow afterwards to configure duration, passing
    percentage, audience, etc. before publishing it to students."""
    q = scope_owned(
        select(QuestionSet).options(selectinload(QuestionSet.items)).where(QuestionSet.id == set_id),
        QuestionSet,
        admin,
    )
    qset = (await db.execute(q)).scalar_one_or_none()
    if not qset:
        raise HTTPException(404, "Question set not found")
    try:
        quiz = await question_bank.publish_set_as_quiz(
            db,
            owner_id=admin.id,
            organization_id=admin.organization_id,
            question_set=qset,
            title=payload.title,
            scheduled_start=payload.scheduled_start,
            scheduled_end=payload.scheduled_end,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return quiz


# ── Exam taxonomy (shared platform catalog + each org's own exams) ─────────
# Two kinds of row share the exams table (see app/models/exam.py):
#   organization_id IS NULL     -> shared platform catalog (JEE, NEET...),
#                                  editable ONLY by a Super Admin, since it
#                                  backs the public /exams catalog every
#                                  organization reads from.
#   organization_id == <org>    -> that organization's own private exam
#                                  (e.g. a college's internal entrance
#                                  test), editable by that org's Admin or
#                                  Manager, invisible to every other org
#                                  and never served by the public /exams
#                                  routes (see app/routers/exams.py).
# Gated on get_admin_user (any admin-side user) rather than
# get_super_admin_user so every organization can manage its own exams;
# _exam_visible_to / _assert_exam_editable below are what actually keep a
# non-super-admin from reading/touching another org's rows or the shared
# catalog.

def _exam_visible_to(query, user: User):
    """Rows this admin is allowed to SEE: a Super Admin sees every exam;
    an org Admin/Manager sees ONLY their own organization's exams (their
    college's CAT1/CAT2/Model/Terminal/Practical...), never the shared
    platform catalog."""
    if user.role == UserRole.SUPER_ADMIN:
        return query
    if user.organization_id is None:
        # `== None` would compile to IS NULL and match the shared catalog.
        return query.where(Exam.id.is_(None))  # matches nothing
    return query.where(Exam.organization_id == user.organization_id)


def _assert_exam_editable(exam: Exam, user: User):
    """Rows this admin is allowed to WRITE to: a Super Admin can edit
    anything, including the shared catalog. Anyone else can only edit an
    exam that belongs to their own organization -- never the shared
    catalog, and never another organization's exam (404, not 403, so its
    existence isn't revealed to an org that can't see it either way)."""
    if user.role == UserRole.SUPER_ADMIN:
        return
    if exam.organization_id is None or exam.organization_id != user.organization_id:
        raise HTTPException(404, "Exam not found")


@router.get("/exams", response_model=List[ExamOut])
async def admin_list_exams(
    category: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = _exam_visible_to(select(Exam), current_user).order_by(Exam.order_index, Exam.name)
    if category:
        q = q.where(Exam.category == category)
    result = await db.execute(q)
    return result.scalars().all()


@router.post("/exams", response_model=ExamDetailOut, status_code=201)
async def create_exam(data: ExamCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    valid_categories = {e.value for e in ExamCategoryEnum}
    if data.category not in valid_categories:
        raise HTTPException(400, f"Invalid category '{data.category}'")
    slug = data.slug.strip().lower()
    if not slug:
        raise HTTPException(400, "slug is required")
    # A Super Admin creates a shared platform-catalog exam (organization_id
    # stays NULL) -- same behaviour as before. Anyone else creates a
    # private exam scoped to their own organization; their account must
    # actually belong to one. Determined before the clash check below so
    # that check can be scoped correctly (see Exam.slug in
    # app/models/exam.py -- slug is only unique WITHIN a namespace: the
    # shared catalog, or one organization's own exams -- not globally).
    if current_user.role == UserRole.SUPER_ADMIN:
        organization_id = None
    else:
        if not current_user.organization_id:
            raise HTTPException(400, "Your account isn't attached to an organization")
        organization_id = current_user.organization_id
    existing = (await db.execute(
        select(Exam).where(
            Exam.slug == slug,
            Exam.organization_id == organization_id if organization_id is not None else Exam.organization_id.is_(None),
        )
    )).scalar_one_or_none()
    if existing:
        raise HTTPException(400, f"An exam with slug '{slug}' already exists")
    exam = Exam(**{**data.model_dump(), "slug": slug, "organization_id": organization_id})
    db.add(exam)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(400, f"An exam with slug '{slug}' already exists")
    result = await db.execute(
        select(Exam).options(selectinload(Exam.subjects)).where(Exam.id == exam.id)
    )
    return result.scalar_one()


@router.get("/exams/{exam_id}", response_model=ExamDetailOut)
async def admin_get_exam(exam_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    result = await db.execute(
        _exam_visible_to(
            select(Exam).options(selectinload(Exam.subjects)).where(Exam.id == exam_id),
            current_user,
        )
    )
    exam = result.scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    return exam


@router.put("/exams/{exam_id}", response_model=ExamDetailOut)
async def update_exam(exam_id: int, data: ExamUpdate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    _assert_exam_editable(exam, current_user)
    updates = data.model_dump(exclude_none=True)
    if "category" in updates and updates["category"] not in {e.value for e in ExamCategoryEnum}:
        raise HTTPException(400, f"Invalid category '{updates['category']}'")
    if "slug" in updates:
        slug = updates["slug"].strip().lower()
        if not slug:
            raise HTTPException(400, "slug can't be empty")
        if slug != exam.slug:
            clash = (await db.execute(
                select(Exam).where(
                    Exam.slug == slug,
                    Exam.id != exam_id,
                    Exam.organization_id == exam.organization_id if exam.organization_id is not None else Exam.organization_id.is_(None),
                )
            )).scalar_one_or_none()
            if clash:
                raise HTTPException(400, f"An exam with slug '{slug}' already exists")
        updates["slug"] = slug
    for field, value in updates.items():
        setattr(exam, field, value)
    await db.commit()
    result = await db.execute(
        select(Exam).options(selectinload(Exam.subjects)).where(Exam.id == exam_id)
    )
    return result.scalar_one()


@router.delete("/exams/{exam_id}", status_code=204)
async def delete_exam(exam_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    """Deletes the exam and its subjects. Any Quiz tagged with this exam
    keeps existing (ON DELETE SET NULL on Quiz.exam_id/exam_subject_id) --
    it just falls out of the catalog, same as unpublishing."""
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    _assert_exam_editable(exam, current_user)
    await db.delete(exam)
    await db.commit()


@router.post("/exams/{exam_id}/subjects", response_model=ExamDetailOut, status_code=201)
async def add_exam_subject(
    exam_id: int, data: ExamSubjectCreate,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user),
):
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    _assert_exam_editable(exam, current_user)
    slug = data.slug.strip().lower()
    if not slug:
        raise HTTPException(400, "slug is required")
    clash = (await db.execute(
        select(ExamSubject).where(ExamSubject.exam_id == exam_id, ExamSubject.slug == slug)
    )).scalar_one_or_none()
    if clash:
        raise HTTPException(400, f"This exam already has a subject with slug '{slug}'")
    subject = ExamSubject(exam_id=exam_id, slug=slug, name=data.name.strip(), order_index=data.order_index)
    db.add(subject)
    await db.commit()
    result = await db.execute(
        select(Exam).options(selectinload(Exam.subjects)).where(Exam.id == exam_id)
    )
    return result.scalar_one()


@router.put("/exams/{exam_id}/subjects/{subject_id}", response_model=ExamDetailOut)
async def update_exam_subject(
    exam_id: int, subject_id: int, data: ExamSubjectUpdate,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user),
):
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    _assert_exam_editable(exam, current_user)
    subject = (await db.execute(
        select(ExamSubject).where(ExamSubject.id == subject_id, ExamSubject.exam_id == exam_id)
    )).scalar_one_or_none()
    if not subject:
        raise HTTPException(404, "Exam subject not found")
    updates = data.model_dump(exclude_none=True)
    if "slug" in updates:
        slug = updates["slug"].strip().lower()
        if slug != subject.slug:
            clash = (await db.execute(
                select(ExamSubject).where(
                    ExamSubject.exam_id == exam_id, ExamSubject.slug == slug, ExamSubject.id != subject_id,
                )
            )).scalar_one_or_none()
            if clash:
                raise HTTPException(400, f"This exam already has a subject with slug '{slug}'")
        updates["slug"] = slug
    for field, value in updates.items():
        setattr(subject, field, value)
    await db.commit()
    result = await db.execute(
        select(Exam).options(selectinload(Exam.subjects)).where(Exam.id == exam_id)
    )
    return result.scalar_one()


@router.delete("/exams/{exam_id}/subjects/{subject_id}", status_code=204)
async def delete_exam_subject(
    exam_id: int, subject_id: int,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user),
):
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    _assert_exam_editable(exam, current_user)
    subject = (await db.execute(
        select(ExamSubject).where(ExamSubject.id == subject_id, ExamSubject.exam_id == exam_id)
    )).scalar_one_or_none()
    if not subject:
        raise HTTPException(404, "Exam subject not found")
    await db.delete(subject)
    await db.commit()
