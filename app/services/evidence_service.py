"""Evidence capture: save the triggering frame for confirmed high-severity
proctoring events. Not every frame is stored — only frames tied to a
confirmed event, and retention is configurable via EVIDENCE_RETENTION_DAYS
(cleanup is a separate scheduled job, not implemented here yet).
"""
import os
import uuid
from datetime import datetime

from app.models.face import Evidence
from app.models.quiz import now_ist


def _storage_dir() -> str:
    path = os.getenv("EVIDENCE_STORAGE_PATH", "./evidence")
    os.makedirs(path, exist_ok=True)
    return path


def save_evidence_frame(session_id: int, event_id: int | None, raw: bytes, evidence_type: str, metadata: dict | None = None) -> Evidence:
    """Write raw frame bytes to disk and return an (uncommitted) Evidence row.

    Caller is responsible for db.add(row) + commit inside its own transaction,
    matching how the rest of the proctoring router batches its writes.
    """
    day_dir = os.path.join(_storage_dir(), datetime.utcnow().strftime("%Y-%m-%d"))
    os.makedirs(day_dir, exist_ok=True)
    filename = f"{session_id}_{event_id or 'na'}_{uuid.uuid4().hex}.jpg"
    file_path = os.path.join(day_dir, filename)
    with open(file_path, "wb") as fh:
        fh.write(raw)
    return Evidence(
        session_id=session_id,
        event_id=event_id,
        evidence_type=evidence_type,
        file_path=file_path,
        captured_at=now_ist(),
        metadata_json=metadata or {},
    )


def save_live_evidence_file(channel_code: str, user_id: int, raw: bytes, signal: str) -> str:
    """Store a flagged live-quiz frame on disk and return its path. The Evidence
    row is created later, when the live result is saved as a quiz attempt."""
    day_dir = os.path.join(_storage_dir(), datetime.utcnow().strftime("%Y-%m-%d"), "live")
    os.makedirs(day_dir, exist_ok=True)
    path = os.path.join(day_dir, f"{channel_code}_{user_id}_{signal}_{uuid.uuid4().hex}.jpg")
    with open(path, "wb") as fh:
        fh.write(raw)
    return path
