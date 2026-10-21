from pydantic import BaseModel, EmailStr
from datetime import datetime


class EmailTemplateOut(BaseModel):
    """One entry per key in app/services/email_templates.py:TEMPLATE_DEFS
    (currently quiz_invite/submission_ack/result), always returned even
    for a key the org has never touched -- subject/body_html are the
    org's own saved override (None if they haven't set one for that
    field), default_subject/default_body_html are the built-in fallback
    text so the admin UI can show both side by side without a second
    request."""
    template_key: str
    label: str
    description: str
    variables: list[str]
    enabled: bool
    subject: str | None = None
    body_html: str | None = None
    default_subject: str
    default_body_html: str
    is_customized: bool
    updated_at: datetime | None = None


class EmailTemplateUpdate(BaseModel):
    """All fields optional -- omit a field to leave it as currently
    stored. Send subject='' or body_html='' (an explicit empty string) to
    clear a previously-set override and fall back to the built-in default
    for just that field, same convention as
    OrganizationEmailSettingsUpdate.smtp_password (see
    app/schemas/organization.py)."""
    enabled: bool | None = None
    subject: str | None = None
    body_html: str | None = None


class EmailTemplateTestRequest(BaseModel):
    to_email: EmailStr
