"""
Resolves the SMTP config a given organization should send email through --
its own settings (OrganizationEmailSettings, see app/models/organization.py)
if it has any configured, otherwise the server-wide SMTP_* values from .env
(see app/core/email_client.py) so email sending doesn't silently stop
working for organizations that haven't touched the new per-org settings
yet.

Every call site that sends student-facing email (quiz-available notices,
results, account credentials, admin's manual batch email) should resolve
its config through get_org_smtp_config() here rather than calling
email_client.is_configured()/send_*() with no config and relying on the
.env defaults directly -- that's what makes per-organization sending
actually take effect.
"""

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core import email_client
from app.models.organization import OrganizationEmailSettings


async def get_org_smtp_config(db: AsyncSession, organization_id: Optional[int]) -> dict:
    """Returns a fully-resolved SMTP config dict (host/port/username/
    password/from_email/from_name/use_tls/use_ssl) ready to hand to any
    email_client.send_*(..., smtp_config=...) call.

    Field-by-field fallback: an org can set only SOME fields (e.g. just
    swap the from-name/from-email while still using the platform's SMTP
    relay) -- any field left blank falls back to the matching .env value
    rather than requiring an all-or-nothing override. If the org has no
    row here at all, this is identical to the global .env config.
    """
    fallback = {
        "host": email_client.SMTP_HOST,
        "port": email_client.SMTP_PORT,
        "username": email_client.SMTP_USERNAME,
        "password": email_client.SMTP_PASSWORD,
        "from_email": email_client.SMTP_FROM_EMAIL,
        "from_name": email_client.SMTP_FROM_NAME,
        "use_tls": email_client.SMTP_USE_TLS,
        "use_ssl": email_client.SMTP_USE_SSL,
    }
    if organization_id is None:
        return fallback

    settings = await db.get(OrganizationEmailSettings, organization_id)
    if not settings:
        return fallback

    decrypted_password = crypto.decrypt_secret(settings.smtp_password_encrypted or "")

    return {
        "host": settings.smtp_host or fallback["host"],
        "port": settings.smtp_port or fallback["port"],
        "username": settings.smtp_username or fallback["username"],
        "password": decrypted_password or fallback["password"],
        "from_email": settings.smtp_from_email or fallback["from_email"],
        "from_name": settings.smtp_from_name or fallback["from_name"],
        "use_tls": settings.smtp_use_tls if settings.smtp_use_tls is not None else fallback["use_tls"],
        "use_ssl": settings.smtp_use_ssl if settings.smtp_use_ssl is not None else fallback["use_ssl"],
    }
