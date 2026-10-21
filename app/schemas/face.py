from datetime import datetime
from pydantic import BaseModel


class FaceEnrollOut(BaseModel):
    candidate_id: int
    quality_score: float
    enrolled_at: datetime


class FaceVerifyOut(BaseModel):
    matched: bool
    similarity: float
    confidence: float
    threshold: float
    message: str


class FaceStatusOut(BaseModel):
    enrolled: bool
    candidate_id: int
    quality_score: float | None = None
    enrolled_at: datetime | None = None


class GuestFaceEnrollOut(BaseModel):
    quality_score: float
    enrolled_at: datetime


class GuestFaceStatusOut(BaseModel):
    enrolled: bool
    quality_score: float | None = None
    enrolled_at: datetime | None = None
