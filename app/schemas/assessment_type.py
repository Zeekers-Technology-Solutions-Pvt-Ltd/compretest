"""Schemas for the admin-managed Assessment Type list (see
app/models/assessment_type.py). Backs app/routers/assessment_types.py,
which lets an admin list/create/rename/delete the assessment types their
organization uses (CAT1, CAT2, OCR, MODEL, TERMINAL, ...) instead of that
list being hardcoded on the frontend.
"""
from datetime import datetime

from pydantic import BaseModel


class AssessmentTypeOut(BaseModel):
    id: int
    name: str
    created_at: datetime

    class Config:
        from_attributes = True


class AssessmentTypeCreate(BaseModel):
    name: str


class AssessmentTypeUpdate(BaseModel):
    name: str
