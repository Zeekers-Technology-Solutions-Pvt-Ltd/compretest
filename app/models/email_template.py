"""Per-organization, per-template-type email content overrides.

Lets an org admin customize the subject/body of the exam-lifecycle emails
(invite/link, submission confirmation, result) from one place -- see
GET/PUT /admin/organization/email-templates in app/routers/organization.py
-- instead of every organization getting the same fixed wording baked
into app/core/email_client.py.

One row per (organization_id, template_key); a key with no row (or a
disabled/blank row) just falls back to the built-in default text for that
key -- see TEMPLATE_DEFS/render_template() in
app/services/email_templates.py, which is the only place that resolves
"custom row, or default" into the actual subject/text/html sent. This
mirrors OrganizationEmailSettings (see app/models/organization.py) in
spirit: additive, org-scoped, safe to leave untouched.
"""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from app.database import Base
from app.models.organization import now_ist


class EmailTemplate(Base):
    __tablename__ = "email_templates"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    # One of the keys in email_templates.py:TEMPLATE_DEFS -- currently
    # "quiz_invite" (exam invite/link), "submission_ack" (exam submitted
    # confirmation), "result" (exam result). Not an Enum column so a new
    # template type can be added purely in TEMPLATE_DEFS without a migration.
    template_key = Column(String, nullable=False, index=True)
    # False = temporarily fall back to the built-in default without losing
    # the admin's saved subject/body_html (distinct from clearing them).
    enabled = Column(Boolean, nullable=False, default=True)
    subject = Column(String, nullable=True)
    body_html = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=now_ist, onupdate=now_ist, nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "template_key", name="uq_email_template_org_key"),
    )
