"""Enroll/verify orchestration + at-rest encryption for face embeddings.

Embeddings are Fernet-encrypted before hitting the DB. FACE_EMBEDDING_KEY
must be a urlsafe-base64 32-byte key (generate with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`)
and must never be committed to source control.

CPU-bound ONNX inference (extract_embedding) is kept out of these functions
on purpose — callers should run it via fastapi.concurrency.run_in_threadpool
before calling enroll_candidate/verify_candidate, so the event loop isn't
blocked. See app/routers/proctoring.py for the calling pattern.
"""
import os
from functools import lru_cache

import numpy as np
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.face.arcface_service import DetectorUnavailable, FaceQualityError, cosine_similarity, extract_embedding
from app.models.face import FaceEmbedding
from app.models.quiz import now_ist

__all__ = [
    "DetectorUnavailable",
    "FaceQualityError",
    "extract_embedding",
    "enroll_candidate",
    "verify_candidate",
    "get_status",
    "build_guest_key",
    "enroll_guest",
    "verify_guest",
]


def build_guest_key(quiz_id: int, email: str) -> str:
    """Stable identity key for a guest's face embedding. Guests have no
    user_id and no attempt yet at enrollment time (see QuizPermissions --
    the identity photo is captured before beginAttempt() runs), so this
    reuses (quiz_id, email) the same way guest_attempt_stats already ties
    retake limits to email (see app/routers/public.py). Case-insensitive."""
    return f"{quiz_id}:{email.strip().lower()}"


class EncryptionKeyMissing(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = os.getenv("FACE_EMBEDDING_KEY", "").strip()
    if not key:
        raise EncryptionKeyMissing(
            "FACE_EMBEDDING_KEY is not set. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    return Fernet(key.encode())


def _encrypt(vector: np.ndarray) -> bytes:
    return _fernet().encrypt(vector.astype(np.float32).tobytes())


def _decrypt(blob: bytes) -> np.ndarray:
    try:
        raw = _fernet().decrypt(blob)
    except InvalidToken as exc:
        raise RuntimeError("Stored face embedding could not be decrypted (wrong/rotated key?)") from exc
    return np.frombuffer(raw, dtype=np.float32)


async def _get_embedding_row(db: AsyncSession, candidate_id: int | None = None, guest_key: str | None = None) -> FaceEmbedding | None:
    if candidate_id is not None:
        return (await db.execute(select(FaceEmbedding).where(FaceEmbedding.candidate_id == candidate_id))).scalar_one_or_none()
    return (await db.execute(select(FaceEmbedding).where(FaceEmbedding.guest_key == guest_key))).scalar_one_or_none()


async def _enroll(db: AsyncSession, embedding: np.ndarray, quality: float, *, candidate_id: int | None = None, guest_key: str | None = None) -> FaceEmbedding:
    """Shared upsert behind enroll_candidate/enroll_guest. Caller must have
    run extract_embedding() in a threadpool first (see router)."""
    existing = await _get_embedding_row(db, candidate_id, guest_key)
    encrypted = _encrypt(embedding)
    if existing:
        existing.embedding = encrypted
        existing.quality_score = quality
        existing.updated_at = now_ist()
        row = existing
    else:
        row = FaceEmbedding(candidate_id=candidate_id, guest_key=guest_key, embedding=encrypted, quality_score=quality)
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _verify(db: AsyncSession, live_embedding: np.ndarray, live_quality: float, *, candidate_id: int | None = None, guest_key: str | None = None) -> dict:
    """Shared comparison behind verify_candidate/verify_guest. Caller must
    have run extract_embedding() in a threadpool first."""
    row = await _get_embedding_row(db, candidate_id, guest_key)
    if row is None:
        raise FaceQualityError("No reference photo has been enrolled yet")
    stored_embedding = _decrypt(row.embedding)
    similarity = cosine_similarity(live_embedding, stored_embedding)
    threshold = float(os.getenv("FACE_MATCH_THRESHOLD", "0.60"))
    matched = similarity >= threshold
    return {
        "matched": matched,
        "similarity": round(similarity, 4),
        "confidence": round(live_quality, 4),
        "threshold": threshold,
        "message": "Face verification successful" if matched else "Face does not match enrolled reference photo",
    }


async def enroll_candidate(db: AsyncSession, candidate_id: int, embedding: np.ndarray, quality: float) -> dict:
    """Persist an already-extracted embedding for a logged-in candidate."""
    row = await _enroll(db, embedding, quality, candidate_id=candidate_id)
    return {"candidate_id": candidate_id, "quality_score": quality, "enrolled_at": row.updated_at}


async def verify_candidate(db: AsyncSession, candidate_id: int, live_embedding: np.ndarray, live_quality: float) -> dict:
    """Compare an already-extracted live embedding against the stored one
    for a logged-in candidate."""
    return await _verify(db, live_embedding, live_quality, candidate_id=candidate_id)


async def get_status(db: AsyncSession, candidate_id: int) -> dict:
    row = await _get_embedding_row(db, candidate_id=candidate_id)
    if row is None:
        return {"enrolled": False, "candidate_id": candidate_id}
    return {"enrolled": True, "candidate_id": candidate_id, "quality_score": row.quality_score, "enrolled_at": row.updated_at}


async def enroll_guest(db: AsyncSession, quiz_id: int, email: str, embedding: np.ndarray, quality: float) -> dict:
    """Guest counterpart of enroll_candidate, keyed by build_guest_key(quiz_id,
    email) instead of a user id -- see app/routers/public.py's
    POST /public/quizzes/{slug}/face/enroll."""
    guest_key = build_guest_key(quiz_id, email)
    row = await _enroll(db, embedding, quality, guest_key=guest_key)
    return {"quality_score": quality, "enrolled_at": row.updated_at}


async def verify_guest(db: AsyncSession, quiz_id: int, email: str, live_embedding: np.ndarray, live_quality: float) -> dict:
    """Guest counterpart of verify_candidate, used from
    app/services/proctoring_ingest.py when a proctoring session has no
    user_id (guest attempt)."""
    return await _verify(db, live_embedding, live_quality, guest_key=build_guest_key(quiz_id, email))


async def get_guest_status(db: AsyncSession, quiz_id: int, email: str) -> dict:
    row = await _get_embedding_row(db, guest_key=build_guest_key(quiz_id, email))
    if row is None:
        return {"enrolled": False}
    return {"enrolled": True, "quality_score": row.quality_score, "enrolled_at": row.updated_at}
