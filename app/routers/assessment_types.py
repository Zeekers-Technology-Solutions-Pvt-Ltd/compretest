"""Assessment Type CRUD -- lets an admin manage the org's list of
assessment types (CAT1, CAT2, OCR, MODEL, TERMINAL, ...) instead of that
list being hardcoded on the frontend (see app/models/assessment_type.py
for why this exists and how it relates to AIGenerateRequest.assessment_type).

Same org-scoped (organization_id only, not scope_owned) reasoning already
used in app/routers/courses.py: any Admin or Manager in the organization
can see/use/edit any of its assessment types, not just ones they created.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.core.security import get_admin_user
from app.models.assessment_type import AssessmentType
from app.models.user import User
from app.schemas.assessment_type import AssessmentTypeOut, AssessmentTypeCreate, AssessmentTypeUpdate

router = APIRouter(prefix="/admin/assessment-types", tags=["Assessment Types"])


@router.get("", response_model=list[AssessmentTypeOut])
async def list_assessment_types(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    if current_user.organization_id is None:
        return []
    result = await db.execute(
        select(AssessmentType)
        .where(AssessmentType.organization_id == current_user.organization_id)
        .order_by(AssessmentType.name)
    )
    return result.scalars().all()


@router.post("", response_model=AssessmentTypeOut, status_code=201)
async def create_assessment_type(
    data: AssessmentTypeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    if not current_user.organization_id:
        raise HTTPException(400, "Your account isn't attached to an organization")
    name = data.name.strip().upper()
    if not name:
        raise HTTPException(400, "Assessment type name is required")
    row = AssessmentType(organization_id=current_user.organization_id, name=name)
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"Assessment type '{name}' already exists")
    await db.refresh(row)
    return row


@router.patch("/{assessment_type_id}", response_model=AssessmentTypeOut)
async def update_assessment_type(
    assessment_type_id: int,
    data: AssessmentTypeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    row = await _get_or_404(db, assessment_type_id, current_user)
    name = data.name.strip().upper()
    if not name:
        raise HTTPException(400, "Assessment type name can't be empty")
    row.name = name
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"Assessment type '{name}' already exists")
    await db.refresh(row)
    return row


@router.delete("/{assessment_type_id}", status_code=204)
async def delete_assessment_type(
    assessment_type_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Deleting a row here only removes it from the picker -- any
    batch/question already stamped with this name keeps its label
    untouched (assessment_type is a denormalized string, not a foreign
    key -- see app/models/assessment_type.py)."""
    row = await _get_or_404(db, assessment_type_id, current_user)
    await db.delete(row)
    await db.commit()


async def _get_or_404(db: AsyncSession, assessment_type_id: int, current_user: User) -> AssessmentType:
    result = await db.execute(
        select(AssessmentType).where(
            AssessmentType.id == assessment_type_id,
            AssessmentType.organization_id == current_user.organization_id,
        )
    )
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Assessment type not found")
    return row
