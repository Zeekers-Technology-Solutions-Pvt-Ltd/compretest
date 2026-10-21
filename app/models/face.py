"""Biometric identity records for face-verification proctoring.

Face embeddings are sensitive biometric data. They are stored encrypted at
rest (Fernet, key from FACE_EMBEDDING_KEY) and are never returned through
any API response — only match/no-match + similarity scores are exposed.
Evidence files are stored on disk (path only in DB) and are access-controlled
through admin/owner-only endpoints, never served as public URLs.
"""
from sqlalchemy import CheckConstraint, Column, DateTime, Float, ForeignKey, Integer, JSON, LargeBinary, String
from app.database import Base
from app.models.quiz import now_ist


class FaceEmbedding(Base):
    __tablename__ = "face_embeddings"

    id = Column(Integer, primary_key=True, index=True)
    # Nullable: guests have no user row to key an embedding to. Exactly one
    # of candidate_id/guest_key is set, enforced by the check constraint
    # below -- see guest_key for how guest embeddings are keyed instead.
    candidate_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, unique=True, index=True)
    # Guest identity key, built from (quiz_id, email) via
    # app.services.face_service.build_guest_key -- guests have no stable id
    # before an attempt exists, but quiz_id+email is already how guest
    # retake limits are tracked (see guest_attempt_stats in
    # app/routers/public.py), so it's reused here too.
    guest_key = Column(String, nullable=True, unique=True, index=True)
    embedding = Column(LargeBinary, nullable=False)  # Fernet-encrypted ArcFace vector (bytes)
    model_name = Column(String, nullable=False, default="arcface")
    quality_score = Column(Float, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=now_ist)
    updated_at = Column(DateTime, nullable=False, default=now_ist, onupdate=now_ist)

    __table_args__ = (
        CheckConstraint(
            "(candidate_id IS NOT NULL) != (guest_key IS NOT NULL)",
            name="ck_face_embeddings_one_identity",
        ),
    )


class Evidence(Base):
    __tablename__ = "evidence"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("proctoring_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    event_id = Column(Integer, ForeignKey("proctoring_events.id", ondelete="CASCADE"), nullable=True, index=True)
    evidence_type = Column(String, nullable=False)  # e.g. "frame", "face_verify"
    file_path = Column(String, nullable=False)
    captured_at = Column(DateTime, nullable=False, default=now_ist)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=now_ist)
