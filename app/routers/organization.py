"""Organization profile + Manager management -- Org Admin only.

Kept as its own router rather than folded into the already-huge
app/routers/admin.py: everything here is gated on get_org_admin_user (role
== 'admin'), which is a strictly narrower audience than the rest of
admin.py's get_admin_user (admin OR manager).

Organizations themselves are created manually (seed script / direct DB
insert) for now -- there is intentionally no POST /admin/organization here.
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.core.security import get_org_admin_user, hash_password
from app.core import imagekit_client, email_client, crypto
from app.services import org_email
from app.services import email_templates as email_templates_service
from app.models.user import User, UserRole
from app.models.organization import Organization, OrganizationEmailSettings
from app.models.email_template import EmailTemplate
from app.schemas.organization import (
    OrganizationOut,
    OrganizationUpdate,
    ManagerCreate,
    ManagerOut,
    OrganizationEmailSettingsOut,
    OrganizationEmailSettingsUpdate,
    OrganizationEmailSettingsTestRequest,
)
from app.schemas.email_template import EmailTemplateOut, EmailTemplateUpdate, EmailTemplateTestRequest

router = APIRouter(prefix="/admin", tags=["Admin - Organization"])

# Same cap + allow-list as profile/question image uploads (see
# app/routers/auth.py, app/routers/admin.py) -- kept as a local constant
# here rather than importing theirs, so this endpoint's limits are free to
# diverge independently later.
MAX_LOGO_BYTES = 5 * 1024 * 1024  # 5MB
ALLOWED_LOGO_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


@router.get("/organization", response_model=OrganizationOut)
async def get_my_organization(
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.organization_id is None:
        raise HTTPException(404, "No organization is set up for this admin account yet")
    org = await db.get(Organization, current_user.organization_id)
    if not org:
        raise HTTPException(404, "Organization not found")
    return org


@router.put("/organization", response_model=OrganizationOut)
async def update_my_organization(
    data: OrganizationUpdate,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.organization_id is None:
        raise HTTPException(404, "No organization is set up for this admin account yet")
    org = await db.get(Organization, current_user.organization_id)
    if not org:
        raise HTTPException(404, "Organization not found")

    if data.name is not None:
        org.name = data.name
    if data.description is not None:
        org.description = data.description

    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@router.post("/organization/logo", response_model=OrganizationOut)
async def upload_organization_logo(
    file: UploadFile = File(...),
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Upload/replace the organization's logo -- shown in the sidebar
    (frontend reads Organization.logo_url, same as it already does for
    User.profile_url). Kept as its own endpoint rather than folded into
    PUT /organization, mirroring POST /auth/profile-picture."""
    if current_user.organization_id is None:
        raise HTTPException(404, "No organization is set up for this admin account yet")
    org = await db.get(Organization, current_user.organization_id)
    if not org:
        raise HTTPException(404, "Organization not found")

    if file.content_type not in ALLOWED_LOGO_TYPES:
        raise HTTPException(400, "Only JPEG, PNG, WEBP or GIF images are allowed")

    contents = await file.read()
    if not contents:
        raise HTTPException(400, "Uploaded file is empty")
    if len(contents) > MAX_LOGO_BYTES:
        raise HTTPException(400, "Logo image must be smaller than 5MB")
    if not imagekit_client.is_valid_image(contents, file.content_type):
        raise HTTPException(400, "Image contents do not match the declared file type")

    try:
        url = imagekit_client.upload_organization_logo(contents, file.filename or "logo", org.id)
    except RuntimeError as e:
        raise HTTPException(500, str(e))

    org.logo_url = url
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@router.delete("/organization/logo", response_model=OrganizationOut)
async def remove_organization_logo(
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.organization_id is None:
        raise HTTPException(404, "No organization is set up for this admin account yet")
    org = await db.get(Organization, current_user.organization_id)
    if not org:
        raise HTTPException(404, "Organization not found")

    org.logo_url = None
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@router.get("/managers", response_model=list[ManagerOut])
async def list_managers(
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(User).where(
            User.organization_id == current_user.organization_id,
            User.role == UserRole.MANAGER,
        ).order_by(User.created_at.desc())
    )
    return result.scalars().all()


@router.post("/managers", response_model=ManagerOut, status_code=201)
async def create_manager(
    data: ManagerCreate,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")

    result = await db.execute(select(User).where(
        (User.username == data.username) | (User.email == data.email)
    ))
    if result.scalar_one_or_none():
        raise HTTPException(400, "Username or email already exists")

    manager = User(
        name=data.name,
        username=data.username,
        email=data.email,
        hashed_password=hash_password(data.password),
        is_admin=True,
        role=UserRole.MANAGER,
        organization_id=current_user.organization_id,
    )
    db.add(manager)
    await db.commit()
    await db.refresh(manager)
    return manager


@router.delete("/managers/{manager_id}", status_code=204)
async def delete_manager(
    manager_id: int,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(
        User.id == manager_id,
        User.organization_id == current_user.organization_id,
        User.role == UserRole.MANAGER,
    ))
    manager = result.scalar_one_or_none()
    if not manager:
        raise HTTPException(404, "Manager not found in your organization")

    # Quizzes/questions/groups this manager owns are left in place (same
    # SET NULL-on-owner pattern as Quiz.owner_id elsewhere) rather than
    # deleted -- removing a manager shouldn't destroy their students'
    # quiz history. Reassigning ownership to another manager/admin is a
    # separate, deliberate action outside the scope of this endpoint.
    await db.delete(manager)
    await db.commit()


@router.get("/organization/email-settings", response_model=OrganizationEmailSettingsOut)
async def get_organization_email_settings(
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns the org's own SMTP config if any is on file -- password is
    never included, only `password_set` (see OrganizationEmailSettingsOut).
    A brand-new org with no row yet gets back an all-None/default response
    rather than a 404, since "not configured" is a normal, expected state
    (email falls back to the platform-wide .env config -- see
    app/services/org_email.py) rather than an error."""
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")

    settings = await db.get(OrganizationEmailSettings, current_user.organization_id)
    if not settings:
        return OrganizationEmailSettingsOut()

    return OrganizationEmailSettingsOut(
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
        smtp_username=settings.smtp_username,
        smtp_from_email=settings.smtp_from_email,
        smtp_from_name=settings.smtp_from_name,
        smtp_use_tls=settings.smtp_use_tls,
        smtp_use_ssl=settings.smtp_use_ssl,
        password_set=bool(settings.smtp_password_encrypted),
        updated_at=settings.updated_at,
    )


@router.put("/organization/email-settings", response_model=OrganizationEmailSettingsOut)
async def update_organization_email_settings(
    data: OrganizationEmailSettingsUpdate,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Field-by-field update -- any field left as None (i.e. simply not
    sent) keeps its current stored value, so the frontend never has to
    resend the whole form just to change one setting. The one exception
    is smtp_password: since we never return the real value back out, the
    frontend sends '' (an explicit empty string) to deliberately clear a
    previously-set password, vs. omitting the field entirely to leave
    whatever's already stored untouched."""
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")

    settings = await db.get(OrganizationEmailSettings, current_user.organization_id)
    if not settings:
        settings = OrganizationEmailSettings(organization_id=current_user.organization_id)
        db.add(settings)

    if data.smtp_host is not None:
        settings.smtp_host = data.smtp_host.strip() or None
    if data.smtp_port is not None:
        settings.smtp_port = data.smtp_port
    if data.smtp_username is not None:
        settings.smtp_username = data.smtp_username.strip() or None
    if data.smtp_password is not None:
        # '' clears it (falls back to .env again); anything else gets
        # encrypted at rest -- see app/core/crypto.py.
        settings.smtp_password_encrypted = crypto.encrypt_secret(data.smtp_password) if data.smtp_password else None
    if data.smtp_from_email is not None:
        settings.smtp_from_email = data.smtp_from_email
    if data.smtp_from_name is not None:
        settings.smtp_from_name = data.smtp_from_name.strip() or None
    if data.smtp_use_tls is not None:
        settings.smtp_use_tls = data.smtp_use_tls
    if data.smtp_use_ssl is not None:
        settings.smtp_use_ssl = data.smtp_use_ssl

    await db.commit()
    await db.refresh(settings)

    return OrganizationEmailSettingsOut(
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
        smtp_username=settings.smtp_username,
        smtp_from_email=settings.smtp_from_email,
        smtp_from_name=settings.smtp_from_name,
        smtp_use_tls=settings.smtp_use_tls,
        smtp_use_ssl=settings.smtp_use_ssl,
        password_set=bool(settings.smtp_password_encrypted),
        updated_at=settings.updated_at,
    )


@router.post("/organization/email-settings/test", status_code=200)
async def test_organization_email_settings(
    data: OrganizationEmailSettingsTestRequest,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Sends a one-off test email through whatever SMTP config currently
    resolves for this org (own settings if configured, otherwise the
    platform .env -- see get_org_smtp_config in app/services/org_email.py)
    so the admin can confirm host/port/credentials actually work *before*
    relying on them for real student-facing mail. Unlike the fire-and-
    forget send_* helpers used elsewhere, this one is allowed to raise --
    the whole point is to surface the real SMTP error back to the admin."""
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")

    smtp_config = await org_email.get_org_smtp_config(db, current_user.organization_id)
    if not email_client.is_configured(smtp_config):
        raise HTTPException(400, "SMTP is not configured -- fill in host, username, password and from-email first")

    try:
        await run_in_threadpool(
            email_client.send_custom_email,
            data.to_email,
            "QuizV3 test email",
            "This is a test email from your organization's QuizV3 email settings. If you received this, sending is working correctly.",
            "<p>This is a test email from your organization's QuizV3 email settings.</p><p>If you received this, sending is working correctly.</p>",
            smtp_config,
        )
    except Exception as exc:
        raise HTTPException(400, f"Test email failed to send: {exc}")

    return {"sent": True}


# ---------------------------------------------------------------------------
# Email templates -- per-organization customization of the exam-lifecycle
# email wording (see app/models/email_template.py and
# app/services/email_templates.py, which is the module that actually
# resolves "custom row, or default" for every send site). Distinct from
# the SMTP settings above: those control *how* mail is sent (server/
# credentials/sender identity), these control *what* it says.
# ---------------------------------------------------------------------------

# Fictional sample data for the test-send endpoint below -- lets an admin
# preview real rendered output (including their own unsaved-but-already-
# saved customization, via render_template's normal resolution) without
# needing an actual quiz/attempt on hand.
_SAMPLE_CONTEXT_BUILDERS = {
    "quiz_invite": lambda: email_templates_service.quiz_invite_context(
        "Alex", "Sample Quiz", "https://example.com/public/sample-quiz",
        scheduled_start=None, duration_minutes=30, reminder=False,
    ),
    "submission_ack": lambda: {"to_name": "Alex", "quiz_title": "Sample Quiz"},
    "result": lambda: email_templates_service.result_context(
        "Alex", "Sample Quiz", 85.0, 17, 20, 60.0, True,
    ),
}


def _template_out(template_key: str, tpl: email_templates_service.TemplateDef, row: EmailTemplate | None) -> EmailTemplateOut:
    return EmailTemplateOut(
        template_key=template_key,
        label=tpl.label,
        description=tpl.description,
        variables=tpl.variables,
        enabled=row.enabled if row else True,
        subject=row.subject if row else None,
        body_html=row.body_html if row else None,
        default_subject=tpl.default_subject,
        default_body_html=tpl.default_html,
        # A disabled row falls back to the default exactly like no row at
        # all (see render_template), so it shouldn't read as "customized"
        # here either -- only an enabled row with an actual override does.
        is_customized=bool(row and row.enabled and (row.subject or row.body_html)),
        updated_at=row.updated_at if row else None,
    )


@router.get("/organization/email-templates", response_model=list[EmailTemplateOut])
async def list_email_templates(
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """One entry per app/services/email_templates.py:TEMPLATE_DEFS key,
    always all of them even for a brand-new org that's never touched any --
    default_subject/default_body_html let the admin UI show the built-in
    fallback text inline (e.g. as placeholder/preview) without a second
    request per key."""
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")

    rows = await email_templates_service.get_org_templates(db, current_user.organization_id)
    return [
        _template_out(key, tpl, rows.get(key))
        for key, tpl in email_templates_service.TEMPLATE_DEFS.items()
    ]


@router.put("/organization/email-templates/{template_key}", response_model=EmailTemplateOut)
async def update_email_template(
    template_key: str,
    data: EmailTemplateUpdate,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Field-by-field update, same convention as PUT .../email-settings --
    a field simply omitted (None) keeps its current stored value. Send
    subject='' or body_html='' (an explicit empty string) to clear a
    previously-set override and fall back to the built-in default for
    just that field; enabled=False keeps whatever subject/body_html are
    saved but temporarily stops applying them (same distinction as
    OrganizationEmailSettings, just at the template-row level)."""
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")
    tpl = email_templates_service.TEMPLATE_DEFS.get(template_key)
    if not tpl:
        raise HTTPException(404, f"Unknown template key '{template_key}'")

    row = await email_templates_service.get_org_template_row(db, current_user.organization_id, template_key)
    if not row:
        row = EmailTemplate(organization_id=current_user.organization_id, template_key=template_key, enabled=True)
        db.add(row)

    if data.enabled is not None:
        row.enabled = data.enabled
    if data.subject is not None:
        row.subject = data.subject or None
    if data.body_html is not None:
        row.body_html = data.body_html or None

    await db.commit()
    await db.refresh(row)

    return _template_out(template_key, tpl, row)


@router.post("/organization/email-templates/{template_key}/test", status_code=200)
async def test_email_template(
    template_key: str,
    data: EmailTemplateTestRequest,
    current_user: User = Depends(get_org_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Sends this template through the org's own resolved SMTP config
    (own settings if configured, otherwise the platform .env -- same as
    POST .../email-settings/test above), rendered via the normal
    render_template() resolution (so it reflects whatever is actually
    saved right now, default or customized) against fictional sample data
    -- lets the admin see real output without needing a live quiz/attempt.
    Subject is prefixed '[Preview]' so it's never mistaken for a real
    notification in the admin's own inbox."""
    if current_user.organization_id is None:
        raise HTTPException(400, "Your admin account isn't linked to an organization yet")
    if template_key not in email_templates_service.TEMPLATE_DEFS:
        raise HTTPException(404, f"Unknown template key '{template_key}'")

    smtp_config = await org_email.get_org_smtp_config(db, current_user.organization_id)
    if not email_client.is_configured(smtp_config):
        raise HTTPException(400, "SMTP is not configured -- fill in host, username, password and from-email first")

    context = _SAMPLE_CONTEXT_BUILDERS[template_key]()
    subject, text_body, html_body = await email_templates_service.render_template(
        db, current_user.organization_id, template_key, context,
    )

    try:
        await run_in_threadpool(
            email_client.send_custom_email,
            data.to_email, f"[Preview] {subject}", text_body, html_body, smtp_config,
        )
    except Exception as exc:
        raise HTTPException(400, f"Test email failed to send: {exc}")

    return {"sent": True}
