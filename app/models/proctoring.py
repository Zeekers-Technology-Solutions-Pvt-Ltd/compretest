"""Consent-based exam integrity session/event records.

Note: as of the face-verification module, this system DOES store biometric
data (see app/models/face.py: FaceEmbedding, encrypted at rest) and DOES
persist evidence frames for confirmed high-severity events (see Evidence).
Sessions/events here remain review signals, never an automated finding of
misconduct — identity mismatches and behavior flags still require human
review before any action is taken against a candidate.
"""
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, UniqueConstraint
from app.database import Base
from app.models.quiz import now_ist


class ProctoringSession(Base):
    __tablename__ = "proctoring_sessions"

    id = Column(Integer, primary_key=True, index=True)
    attempt_id = Column(Integer, ForeignKey("quiz_attempts.id", ondelete="CASCADE"), nullable=False, index=True)
    # Nullable: guest (public-link) attempts have no User row -- see the
    # /public/attempts/{id}/proctoring/* routes in app/routers/public.py,
    # which create sessions with user_id=None, scoped/authenticated by the
    # attempt's own signed token instead of a user id.
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    consented = Column(Boolean, nullable=False, default=False)
    status = Column(String, nullable=False, default="active", index=True)
    current_risk_score = Column(Float, nullable=False, default=0)
    risk_level = Column(String, nullable=False, default="normal")
    started_at = Column(DateTime, nullable=False, default=now_ist)
    ended_at = Column(DateTime, nullable=True)
    last_score_at = Column(DateTime, nullable=False, default=now_ist)
    created_at = Column(DateTime, nullable=False, default=now_ist)

    __table_args__ = (UniqueConstraint("attempt_id", name="uq_proctoring_session_attempt"),)


class ProctoringEvent(Base):
    __tablename__ = "proctoring_events"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("proctoring_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)
    confidence = Column(Float, nullable=False, default=1)
    severity = Column(String, nullable=False, default="low")
    started_at = Column(DateTime, nullable=False, default=now_ist)
    ended_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Float, nullable=False, default=0)
    occurrence_count = Column(Integer, nullable=False, default=1)
    confirmed = Column(Boolean, nullable=False, default=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=now_ist)
