from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class ProctoringSessionStart(BaseModel):
    attempt_id: int
    consent: bool


class PublicProctoringSessionStart(BaseModel):
    """Guest counterpart of ProctoringSessionStart for POST
    /public/attempts/{attempt_id}/proctoring/start (see app/routers/
    public.py) -- no attempt_id field since the guest's attempt is already
    identified by the URL path + their signed attempt token, not by a
    client-supplied id."""
    consent: bool


class ProctoringEventCreate(BaseModel):
    event_type: str = Field(min_length=1, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProctoringEventOut(BaseModel):
    id: int
    session_id: int
    event_type: str
    confidence: float
    severity: str
    started_at: datetime
    ended_at: datetime | None = None
    duration_seconds: float
    occurrence_count: int
    confirmed: bool
    metadata: dict[str, Any]
    # Per-occurrence contribution to the session's risk score for this
    # event_type (see app/services/risk_score.py:EVENT_WEIGHTS) -- lets the
    # admin see *why* one event type outranks another instead of only a
    # low/medium/high severity bucket. Always populated for a proctoring
    # event since event_type is validated against EVENT_WEIGHTS on ingest.
    risk_weight: float = 0


class ProctoringSessionOut(BaseModel):
    id: int
    attempt_id: int
    user_id: int | None = None  # None for guest (public-link) sessions
    consented: bool
    status: str
    current_risk_score: float
    risk_level: str
    started_at: datetime
    ended_at: datetime | None = None


class FrameAnalysisOut(BaseModel):
    face_count: int
    person_count: int
    phone_detected: bool
    phone_confidence: float
    confirmed_events: list[str] = Field(default_factory=list)


class EvidenceOut(BaseModel):
    """One captured frame behind a confirmed medium/high-severity event
    (see save_evidence_frame in app/services/evidence_service.py -- routine
    frames are never written to disk, only ones tied to a confirmed
    event). `image_url` points at GET /proctoring/admin/evidence/{id}/image
    (auth-gated, streams the file directly -- never a public/static URL)
    rather than embedding the file path, which is never exposed."""
    id: int
    session_id: int
    event_id: int | None = None
    event_type: str | None = None
    evidence_type: str
    captured_at: datetime
    metadata: dict[str, Any]
    image_url: str
