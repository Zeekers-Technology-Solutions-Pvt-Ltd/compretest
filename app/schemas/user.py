from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional


class UserCreate(BaseModel):
    name: str
    username: str
    email: EmailStr
    password: str


class UserLogin(BaseModel):
    username: str
    password: str


class GoogleAuthRequest(BaseModel):
    """Body of POST /auth/google -- the ID token (JWT) handed back by
    Google Identity Services on the frontend's GoogleSignInButton, not
    yet verified server-side (see app/services/google_oauth.py)."""
    credential: str


class EmailOtpVerify(BaseModel):
    """Body of POST /auth/verify-email -- the 6-digit code emailed by
    register()/resend-otp (see app/routers/auth.py)."""
    email: EmailStr
    otp: str


class EmailOtpResendRequest(BaseModel):
    """Body of POST /auth/resend-otp."""
    email: EmailStr


class UserOut(BaseModel):
    id: int
    name: str
    username: str
    email: str
    is_admin: bool
    # 'admin' | 'manager' | 'student' -- see UserRole in app/models/user.py.
    # Frontend uses this (not just is_admin) to tell an org-wide Admin apart
    # from a scoped Manager, e.g. for showing/hiding org & manager management.
    role: str
    organization_id: Optional[int] = None
    profile_url: Optional[str] = None
    # Denormalized from Organization.logo_url (see app/models/organization.py)
    # so every role -- student, manager, admin -- can show the org's logo in
    # the sidebar without needing the admin-only GET /admin/organization.
    # Populated explicitly in app/routers/auth.py (login/me/profile-picture)
    # rather than via the lazy `organization` relationship, which isn't
    # eager-loaded on the User query those routes use.
    organization_logo_url: Optional[str] = None
    # Suspend without deleting -- see User.is_active in app/models/user.py.
    # Defaults True so this field's addition doesn't change any existing
    # UserOut payload for an account that's never been deactivated.
    is_active: bool = True
    # See User.is_email_verified in app/models/user.py. Defaults True for
    # the same reason as is_active above -- every account that predates
    # this field (and every Google sign-in) is already effectively
    # verified.
    is_email_verified: bool = True
    created_at: datetime

    class Config:
        from_attributes = True


class UserActiveUpdate(BaseModel):
    """Super Admin activating/deactivating a self-registered student --
    see PUT /superadmin/students/{user_id}/active in
    app/routers/superadmin.py."""
    is_active: bool


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class AdminStudentCreate(BaseModel):
    """Admin-created account from Student Management / Users page. Same
    shape as self-registration (see UserCreate / POST /auth/register) plus
    an optional `role`.

    - role omitted or "student" (default): always lands as a non-admin
      account, same as before.
    - role "manager": only an org Admin (role == 'admin') may set this --
      a Manager creating a user always gets a student regardless of what's
      sent. Mirrors POST /admin/managers (see app/routers/organization.py)
      so the Users page can create a manager without a separate form.
    - role "admin": not allowed here -- org admins are seeded directly,
      never created through this endpoint.
    """
    name: str
    username: str
    email: EmailStr
    password: str
    role: Optional[str] = "student"
    # Super Admin only -- which organization the new account belongs to
    # (see create_student in app/routers/admin.py). Required when the
    # caller is a Super Admin, since they have no organization_id of their
    # own to default to; ignored for an org Admin/Manager, who can only
    # ever create inside their own organization.
    organization_id: Optional[int] = None


class AdminStudentUpdate(BaseModel):
    """All fields optional — admin can edit just a name, just reset a
    password, etc. without resending everything."""
    name: Optional[str] = None
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    password: Optional[str] = None


class Token(BaseModel):
    access_token: str
    token_type: str
    user: UserOut
