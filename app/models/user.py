from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from zoneinfo import ZoneInfo
from app.database import Base

IST = ZoneInfo("Asia/Kolkata")


def now_ist_naive():
    return datetime.now(IST).replace(tzinfo=None)


# Plain strings (not a native Postgres enum), same rationale as
# Quiz.quiz_type -- lets an existing table pick this up with a simple
# ADD COLUMN + backfill instead of a CREATE TYPE migration.
class UserRole:
    # Platform-wide -- every organization, every org admin/manager/student,
    # plus the public exam catalog (Exam/ExamSubject/Question/Quiz rows
    # with organization_id/owner_id left NULL, see app/models/exam.py and
    # app/models/quiz.py). Not scoped by organization_id at all; every
    # get_super_admin_user-gated route (app/core/security.py) skips the
    # org filter entirely instead of widening it. Self-registered
    # (organization_id IS NULL, role == STUDENT) users are also managed
    # here since they don't belong to any org admin's roster.
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"      # org-wide: every manager/student/quiz under organization_id
    MANAGER = "manager"  # scoped to their own owner_id rows only (today's single-tenant admin behaviour)
    STUDENT = "student"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name=Column(String,nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    # Nullable because a Google-only account (see google_id below) never
    # sets one -- get_current_user/login flows that need a password must
    # check for None rather than assuming every user has one.
    hashed_password = Column(String, nullable=True)
    # Google "sub" claim (stable per-Google-account ID) for Sign in with
    # Google self-registration/login -- see POST /auth/google in
    # app/routers/auth.py. Nullable + unique: most accounts are still
    # password-only; a password account can also link a google_id later
    # by signing in with Google using the same email.
    google_id = Column(String, unique=True, index=True, nullable=True)
    # Kept as-is on purpose: both admin and manager roles have is_admin=True
    # (it's the existing "can reach /admin routes" flag, used all over the
    # codebase) -- `role` below is the new, finer-grained distinction
    # between org-wide admin and scoped manager. Only students have
    # is_admin=False.
    is_admin = Column(Boolean, default=False)
    # See UserRole above. Defaults to "student"; existing admins are
    # backfilled to "admin" by the add_organizations_and_roles migration.
    role = Column(String, nullable=False, default=UserRole.STUDENT, server_default=UserRole.STUDENT)
    # Which Organization (college/company) this user belongs to. Nullable
    # because organizations are created manually for now (see
    # app/models/organization.py) -- a freshly self-registered student has
    # no org until an admin/manager brings them into one (e.g. via a group
    # invite tied to an org, added in a later phase).
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    # Which admin/manager created this account via Student Management
    # (single add or CSV import) -- lets a Manager see students they just
    # added immediately, even before the student is linked to any group,
    # assignment, or quiz attempt (see scope_students()/list_users() in
    # app/routers/admin.py, which otherwise only discovers students
    # through those three link tables). Nullable: self-registered students
    # and accounts created before this column existed have no creator on
    # record.
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    # Suspend without deleting -- used by a Super Admin to deactivate a
    # self-registered (org-less) student, and by get_current_user (see
    # app/core/security.py) to reject a deactivated account's token on
    # every subsequent request rather than only at login. Defaults true so
    # every existing account keeps working unchanged after this column is
    # added.
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # Email verification for a password account (see POST /auth/register /
    # /auth/verify-email in app/routers/auth.py). Defaults true at the DB
    # level (server_default) so every existing row and every Google
    # sign-in (Google already verified that email -- see POST /auth/google)
    # is unaffected; only register() explicitly sets this false for a new
    # password account, which login() then checks before issuing a token.
    is_email_verified = Column(Boolean, nullable=False, default=True, server_default="true")
    # One-time code for the above, bcrypt-hashed the same way as a
    # password (see hash_password/verify_password in app/core/security.py)
    # rather than stored in the clear. All four reset together on a
    # successful verify or a fresh resend.
    email_otp_hash = Column(String, nullable=True)
    email_otp_expires_at = Column(DateTime, nullable=True)
    # Failed-guess counter -- POST /auth/verify-email rejects once this
    # hits MAX_OTP_ATTEMPTS (see app/routers/auth.py), forcing a resend
    # rather than allowing unlimited brute-force guesses against a 6-digit
    # code.
    email_otp_attempts = Column(Integer, nullable=False, default=0, server_default="0")
    # Resend cooldown anchor -- POST /auth/resend-otp checks this against
    # OTP_RESEND_COOLDOWN before sending another code.
    email_otp_last_sent_at = Column(DateTime, nullable=True)
    profile_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=now_ist_naive)

    organization = relationship("Organization", back_populates="users")
    attempts = relationship("QuizAttempt", back_populates="user")
    owned_groups = relationship("Group", back_populates="owner")
    group_memberships = relationship("GroupMember", back_populates="student")
