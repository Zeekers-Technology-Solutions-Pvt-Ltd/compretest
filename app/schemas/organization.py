from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional


class OrganizationOut(BaseModel):
    id: int
    name: str
    slug: Optional[str] = None
    description: Optional[str] = None
    logo_url: Optional[str] = None
    # 'active' | 'suspended' -- see Organization.status in
    # app/models/organization.py. Set only by a Super Admin (see PUT
    # /superadmin/organizations/{id}/status); an org admin can read but
    # not change their own org's status.
    status: str = "active"
    created_at: datetime

    class Config:
        from_attributes = True


class OrganizationWithStats(OrganizationOut):
    """OrganizationOut plus roster counts -- used only by the Super Admin
    org list (GET /superadmin/organizations) so the table can show "42
    students, 3 admins/managers" without a second request per org."""
    student_count: int = 0
    admin_count: int = 0


class OrganizationCreate(BaseModel):
    """Super Admin onboarding a brand-new org -- creates the Organization
    and its first Org Admin in one call (see POST /superadmin/organizations
    in app/routers/superadmin.py). Mirrors ORGANIZATIONS entries in
    app/seed/organization_seed.py, just exposed as a real endpoint instead
    of a script edit. Further managers/admins are added afterwards from
    the Organization page (POST /admin/managers) by that org's own admin.
    """
    name: str
    slug: Optional[str] = None  # derived from name (lowercased, spaces -> '-') if omitted
    description: Optional[str] = None
    admin_name: str
    admin_username: str
    admin_email: EmailStr
    admin_password: str


class OrganizationStatusUpdate(BaseModel):
    """'suspended' blocks every user under the org from logging in (see
    get_current_user in app/core/security.py) without deleting any data;
    'active' lifts it."""
    status: str


class OrganizationUpdate(BaseModel):
    """All fields optional -- org admin can update just the name, etc."""
    name: Optional[str] = None
    description: Optional[str] = None


class ManagerCreate(BaseModel):
    """Org admin creating a Manager account -- same shape as
    AdminStudentCreate (see app/schemas/user.py), but lands with
    role='manager', is_admin=True, organization_id = the creating admin's
    org. A Manager can create/own quizzes and see only their own students,
    never the rest of the organization."""
    name: str
    username: str
    email: EmailStr
    password: str


class ManagerOut(BaseModel):
    id: int
    name: str
    username: str
    email: str
    role: str
    organization_id: Optional[int] = None
    profile_url: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class OrganizationEmailSettingsOut(BaseModel):
    """Never includes the plaintext (or even encrypted) password -- only
    whether one is currently on file, so the frontend can show a masked
    placeholder (e.g. '••••••••') instead of a real value, and only send a
    new one up when the admin actually types a replacement (see
    OrganizationEmailSettingsUpdate.smtp_password below)."""
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_from_email: Optional[str] = None
    smtp_from_name: Optional[str] = None
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    password_set: bool = False
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class OrganizationEmailSettingsUpdate(BaseModel):
    """All fields optional -- an org can fill in only what it wants to
    override; anything left as None keeps its current stored value (see
    PUT /admin/organization/email-settings). Send smtp_password='' (an
    explicit empty string, not omitted) to clear a previously-set password
    and fall back to the platform-wide .env SMTP credentials again."""
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[EmailStr] = None
    smtp_from_name: Optional[str] = None
    smtp_use_tls: Optional[bool] = None
    smtp_use_ssl: Optional[bool] = None


class OrganizationEmailSettingsTestRequest(BaseModel):
    to_email: EmailStr
