"""Super Admin -- platform-wide management.

Covers what no other router covers: Organization lifecycle (onboard a new
college, suspend/reactivate one) and self-registered (org-less) student
accounts. Everything here is gated on get_super_admin_user (role ==
'super_admin', see app/core/security.py) -- a strictly wider audience than
get_org_admin_user, which only ever sees its own organization_id.

The public exam catalog (Exam/ExamSubject -- syllabus, in effect) is
managed via the existing /admin/exams routes in app/routers/admin.py,
which are also now gated on get_super_admin_user rather than the old
"any admin" check. Questions and Quiz rows tagged to an exam (paper_type,
year -- see app/models/quiz.py) go through the ordinary /admin/quizzes and
/admin/questions routes: a Super Admin passes get_admin_user there the
same way any org Admin does (is_admin=True is set identically -- see
app/seed/superadmin_seed.py), and simply leaves organization_id unset when
creating one, exactly like today's public-catalog quizzes already do.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.core.security import get_super_admin_user, hash_password
from app.models.user import User, UserRole
from app.models.organization import Organization
from app.schemas.organization import (
    OrganizationCreate,
    OrganizationOut,
    OrganizationWithStats,
    OrganizationStatusUpdate,
)
from app.schemas.user import UserOut, UserActiveUpdate

router = APIRouter(prefix="/superadmin", tags=["Super Admin"])

ORG_STATUSES = {"active", "suspended"}


# ---------------------------------------------------------------------------
# Organizations
# ---------------------------------------------------------------------------

@router.get("/organizations", response_model=list[OrganizationWithStats])
async def list_organizations(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_super_admin_user),
):
    orgs = (
        await db.execute(select(Organization).order_by(Organization.created_at.desc()))
    ).scalars().all()
    if not orgs:
        return []

    org_ids = [o.id for o in orgs]

    student_rows = await db.execute(
        select(User.organization_id, func.count(User.id))
        .where(User.organization_id.in_(org_ids), User.role == UserRole.STUDENT)
        .group_by(User.organization_id)
    )
    student_counts = dict(student_rows.all())

    admin_rows = await db.execute(
        select(User.organization_id, func.count(User.id))
        .where(User.organization_id.in_(org_ids), User.role.in_([UserRole.ADMIN, UserRole.MANAGER]))
        .group_by(User.organization_id)
    )
    admin_counts = dict(admin_rows.all())

    return [
        OrganizationWithStats(
            **{c.name: getattr(org, c.name) for c in Organization.__table__.columns},
            student_count=student_counts.get(org.id, 0),
            admin_count=admin_counts.get(org.id, 0),
        )
        for org in orgs
    ]


@router.post("/organizations", response_model=OrganizationOut, status_code=201)
async def create_organization(
    data: OrganizationCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_super_admin_user),
):
    """Onboards a new college/company: creates the Organization and its
    first Org Admin together, so a Super Admin never has to touch the
    seed script (app/seed/organization_seed.py) for routine onboarding --
    that script remains available for bulk/offline setup."""
    slug = (data.slug or data.name).strip().lower().replace(" ", "-")
    if not slug:
        raise HTTPException(400, "name or slug is required")

    existing_org = (
        await db.execute(select(Organization).where(Organization.slug == slug))
    ).scalar_one_or_none()
    if existing_org:
        raise HTTPException(400, f"An organization with slug '{slug}' already exists")

    user_clash = (
        await db.execute(
            select(User).where(
                (User.username == data.admin_username) | (User.email == data.admin_email)
            )
        )
    ).scalar_one_or_none()
    if user_clash:
        raise HTTPException(400, "Admin username or email already exists")

    org = Organization(name=data.name.strip(), slug=slug, description=data.description)
    db.add(org)
    await db.flush()  # assign org.id for the admin user below

    admin = User(
        name=data.admin_name,
        username=data.admin_username,
        email=data.admin_email,
        hashed_password=hash_password(data.admin_password),
        is_admin=True,
        role=UserRole.ADMIN,
        organization_id=org.id,
    )
    db.add(admin)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(400, "An organization or admin with that slug/username/email already exists")

    await db.refresh(org)
    return org


@router.put("/organizations/{org_id}/status", response_model=OrganizationOut)
async def update_organization_status(
    org_id: int,
    data: OrganizationStatusUpdate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_super_admin_user),
):
    """Suspending an org blocks every user under it from logging in on
    their very next request (see get_current_user in app/core/security.py)
    without deleting the org or any of its data -- reactivating just flips
    the flag back."""
    if data.status not in ORG_STATUSES:
        raise HTTPException(400, f"status must be one of {sorted(ORG_STATUSES)}")

    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Organization not found")

    org.status = data.status
    await db.commit()
    await db.refresh(org)
    return org


# ---------------------------------------------------------------------------
# Public (self-registered, org-less) students
# ---------------------------------------------------------------------------

@router.get("/students", response_model=list[UserOut])
async def list_public_students(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_super_admin_user),
):
    """Self-registered students only -- role == 'student' AND
    organization_id IS NULL (see POST /auth/register). Org-created
    students already have their own manager/scoping via that org's
    Admin/Manager (see Student Management in app/routers/admin.py) and are
    intentionally not listed here."""
    result = await db.execute(
        select(User)
        .where(User.role == UserRole.STUDENT, User.organization_id.is_(None))
        .order_by(User.created_at.desc())
    )
    return result.scalars().all()


@router.put("/students/{user_id}/active", response_model=UserOut)
async def set_public_student_active(
    user_id: int,
    data: UserActiveUpdate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_super_admin_user),
):
    result = await db.execute(
        select(User).where(
            User.id == user_id, User.role == UserRole.STUDENT, User.organization_id.is_(None)
        )
    )
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(404, "Public (self-registered) student not found")

    student.is_active = data.is_active
    await db.commit()
    await db.refresh(student)
    return student
