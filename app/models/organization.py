from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, ForeignKey
from sqlalchemy.orm import relationship

from app.database import Base

IST = ZoneInfo("Asia/Kolkata")


def now_ist():
    return datetime.now(IST).replace(tzinfo=None)


class Organization(Base):
    """A college/company tenant.

    Created manually (seed script / direct DB insert) for now -- there is
    deliberately no public "create organization" endpoint yet. Once one
    exists, every Admin/Manager/Student user row points at it via
    User.organization_id, and Quiz/Question/Group/TestAssignment carry a
    denormalized copy of the same id (set from the owning user at creation)
    purely so an org-wide Admin query can filter with a single indexed
    column instead of joining through users every time.

    Role semantics (see User.role in app/models/user.py):
      - admin   -> org-wide access: every manager, student, and quiz under
                   this organization_id.
      - manager -> scoped to their own owner_id rows only, same as today's
                   single-tenant "admin" behaviour.
      - student -> takes quizzes; organization_id set from whichever
                   admin/manager onboarded them.
    """

    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    slug = Column(String, unique=True, index=True, nullable=True)
    description = Column(Text, nullable=True)
    # Org logo shown in the sidebar (see app/routers/organization.py's
    # POST/DELETE /admin/organization/logo) -- same ImageKit-hosted-URL
    # pattern as User.profile_url, just scoped to the organization instead
    # of a single user.
    logo_url = Column(String, nullable=True)
    # Set by a Super Admin (see app/routers/superadmin.py) -- "suspended"
    # blocks every user under this org from logging in (checked in
    # get_current_user, app/core/security.py) without deleting the org or
    # any of its data. Defaults "active" so every existing org keeps
    # working unchanged after this column is added.
    status = Column(String, nullable=False, default="active", server_default="active")
    created_at = Column(DateTime, default=now_ist, nullable=False)

    users = relationship("User", back_populates="organization")
    email_settings = relationship(
        "OrganizationEmailSettings",
        back_populates="organization",
        uselist=False,
        cascade="all, delete-orphan",
    )
    courses = relationship(
        "Course",
        back_populates="organization",
        cascade="all, delete-orphan",
    )


class OrganizationEmailSettings(Base):
    """Per-organization SMTP config, so each college/company can send
    student-facing email (quiz-available notices, results, account
    credentials -- see app/core/email_client.py) from their OWN mailbox
    instead of the single global SMTP_* account in the server's .env.

    One-to-one with Organization (organization_id is both the PK and the
    FK) rather than columns bolted directly onto Organization -- keeps
    this isolated (a table that's entirely "secrets + delivery config",
    easy to reason about permissions on) and leaves room to grow later
    (e.g. a `provider` column if a non-SMTP option like SendGrid/OAuth is
    ever added) without reshaping the core Organization row.

    smtp_password is ALWAYS stored encrypted (see app/core/crypto.py) --
    never plaintext, and never returned as plaintext by any GET endpoint
    (see OrganizationEmailSettingsOut in app/schemas/organization.py,
    which exposes only a `password_set: bool` instead of the value).

    get_org_smtp_config() in app/services/org_email.py is the only place
    that decrypts this row back into a usable SMTP config, and it falls
    back to the server-wide .env SMTP_* settings when an org hasn't
    configured its own (or has only partially filled it in) -- so email
    sending never silently stops working during the rollout of this
    feature for orgs that haven't touched the new settings yet.
    """

    __tablename__ = "organization_email_settings"

    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    smtp_host = Column(String, nullable=True)
    smtp_port = Column(Integer, nullable=True)
    smtp_username = Column(String, nullable=True)
    # Encrypted at rest via app/core/crypto.py -- never store/return plaintext.
    smtp_password_encrypted = Column(String, nullable=True)
    smtp_from_email = Column(String, nullable=True)
    smtp_from_name = Column(String, nullable=True)
    smtp_use_tls = Column(Boolean, nullable=False, default=True, server_default="true")
    smtp_use_ssl = Column(Boolean, nullable=False, default=False, server_default="false")
    updated_at = Column(DateTime, default=now_ist, onupdate=now_ist, nullable=False)

    organization = relationship("Organization", back_populates="email_settings")
