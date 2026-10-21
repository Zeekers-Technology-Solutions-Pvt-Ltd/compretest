"""Shared event/frame ingestion logic used by both the REST proctoring
endpoints and the real-time WebSocket endpoint, so temporal-confirmation
and risk-scoring behavior can't drift between the two transports.
"""
import logging
import os
from datetime import timedelta

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.face import FaceEmbedding
from app.models.proctoring import ProctoringEvent, ProctoringSession
from app.models.quiz import Quiz, QuizAttempt, now_ist
from app.services.evidence_service import save_evidence_frame
from app.services.frame_detection import DetectorUnavailable, analyze_frame
from app.services.proctoring_config import resolve_proctoring_config
from app.services.risk_score import EVENT_WEIGHTS, add_event_score, severity_for

logger = logging.getLogger(__name__)

__all__ = [
    "UnsupportedEvent",
    "DetectorUnavailable",
    "CONFIRM_WINDOW_SECONDS",
    "ingest_browser_event",
    "ingest_camera_frame",
    "resolve_session_proctoring_config",
]

CONFIRM_WINDOW_SECONDS = 20
EVIDENCE_MIN_SEVERITY = {"medium", "high"}

# Which proctoring config toggle (see app/services/proctoring_config.py)
# gates each browser-reported event type. Events not listed here (e.g.
# window_blurred/copy_attempt/paste_attempt) are always-on ambient
# signals, regardless of mode -- they're lightweight and never block the
# student on their own.
BROWSER_EVENT_TOGGLES = {
    "tab_switched": "tab_switch_detect",
    "fullscreen_exited": "fullscreen",
    "multi_monitor_detected": "multi_monitor",
    "gaze_away": "camera",
}

# Which config toggle gates each camera-frame-derived signal.
FRAME_EVENT_TOGGLES = {
    "face_not_detected": "multi_face",
    "multiple_faces": "multi_face",
    "unknown_face": "face_identity",
    "phone_detected": "object_detection",
}


class UnsupportedEvent(ValueError):
    """Raised when a client reports an event_type outside EVENT_WEIGHTS."""


async def resolve_session_proctoring_config(db: AsyncSession, session: ProctoringSession) -> dict:
    """Look up the quiz behind this session's attempt and resolve its
    effective proctoring config -- used to gate which signals are even
    scored, and to supply per-quiz warn/auto-submit risk thresholds."""
    row = (await db.execute(
        select(Quiz.security_settings)
        .select_from(QuizAttempt)
        .join(Quiz, Quiz.id == QuizAttempt.quiz_id)
        .where(QuizAttempt.id == session.attempt_id)
    )).scalar_one_or_none()
    return resolve_proctoring_config(row)


async def ingest_browser_event(db: AsyncSession, session: ProctoringSession, event_type: str, metadata: dict) -> ProctoringEvent:
    """Record (or merge into) a client-reported event, e.g. TAB_SWITCHED.
    Repeats inside CONFIRM_WINDOW_SECONDS are merged into one review signal
    rather than treated as independent proof. Commits and refreshes
    session/item so callers can read updated risk_score/risk_level.

    The event is always logged (for audit visibility) even when the
    quiz's proctoring config has this signal's toggle off -- e.g. a
    fullscreen_exited event reported on an "easy" mode quiz where
    fullscreen isn't required. In that case it simply doesn't contribute
    to the risk score (see `scored` below).
    """
    event_type = event_type.strip().lower()
    if event_type not in EVENT_WEIGHTS:
        raise UnsupportedEvent(f"Unsupported proctoring event: {event_type}")

    config = await resolve_session_proctoring_config(db, session)
    toggle = BROWSER_EVENT_TOGGLES.get(event_type)
    scored = not (toggle and not config.get(toggle, True))

    now = now_ist()
    # Anchored to the LAST occurrence (ended_at, falling back to started_at
    # for a not-yet-merged single occurrence), not the first one -- so a
    # signal that keeps recurring every few seconds throughout the exam
    # keeps merging into the same episode instead of silently starting a
    # fresh, never-confirmed row every time more than the window has
    # elapsed since the very first occurrence.
    previous = (await db.execute(select(ProctoringEvent).where(
        ProctoringEvent.session_id == session.id,
        ProctoringEvent.event_type == event_type,
        func.coalesce(ProctoringEvent.ended_at, ProctoringEvent.started_at) >= now - timedelta(seconds=CONFIRM_WINDOW_SECONDS),
    ).order_by(ProctoringEvent.started_at.desc()))).scalars().first()

    if previous:
        previous.occurrence_count += 1
        previous.ended_at = now
        previous.duration_seconds = round((now - previous.started_at).total_seconds(), 2)
        previous.metadata_json = {**(previous.metadata_json or {}), **metadata}
        item = previous
    else:
        item = ProctoringEvent(session_id=session.id, event_type=event_type, confidence=1.0, severity=severity_for(event_type), confirmed=True, metadata_json=metadata)
        db.add(item)

    if scored:
        add_event_score(session, event_type, now, thresholds=config)
    await db.commit()
    await db.refresh(item)
    await db.refresh(session)
    return item


async def _resolve_guest_identity(db: AsyncSession, session: ProctoringSession) -> tuple[int, str] | None:
    """For a guest session (user_id is None), look up the (quiz_id, email)
    pair to key a guest FaceEmbedding on -- see
    face_service.build_guest_key. Returns None if the attempt is gone or
    somehow has no guest_email."""
    row = (await db.execute(
        select(QuizAttempt.quiz_id, QuizAttempt.guest_email).where(QuizAttempt.id == session.attempt_id)
    )).first()
    if not row or not row.guest_email:
        return None
    return row.quiz_id, row.guest_email


async def _check_face_identity(db: AsyncSession, session: ProctoringSession, raw: bytes) -> bool:
    """When the candidate (or, for a guest attempt, the guest) has an
    enrolled reference photo, compare this frame's single detected face
    against it. Returns True (adds the unknown_face signal) only on a
    confident mismatch — never enrolled, detector unavailable, or a
    low-quality frame all fail open (no signal) rather than penalizing a
    student for a lighting glitch or a feature that isn't installed on
    this deployment.
    """
    if os.getenv("FACE_IDENTITY_CHECK_ENABLED", "true").strip().lower() in {"0", "false", "no"}:
        return False
    from app.services import face_service

    if session.user_id is not None:
        enrolled = (await db.execute(
            select(FaceEmbedding.id).where(FaceEmbedding.candidate_id == session.user_id)
        )).scalar_one_or_none()
        if enrolled is None:
            return False
        try:
            embedding, quality = await run_in_threadpool(face_service.extract_embedding, raw)
            result = await face_service.verify_candidate(db, session.user_id, embedding, quality)
            return not result["matched"]
        except Exception:
            # Ambiguous frame (no/blurry/multiple face, model not installed,
            # encryption key missing, etc.) — the face-count signals above
            # already cover "no face"/"multiple faces"; this check only ever
            # adds unknown_face on a clean, confident mismatch.
            logger.debug("Face identity check skipped for session %s", session.id, exc_info=True)
            return False

    # Guest session (no User row) -- same fail-open contract as above, keyed
    # by (quiz_id, guest_email) via face_service.build_guest_key instead of
    # a user id. Only runs at all once a guest has enrolled a reference
    # photo through POST /public/quizzes/{slug}/face/enroll.
    identity = await _resolve_guest_identity(db, session)
    if identity is None:
        return False
    quiz_id, email = identity
    enrolled = (await db.execute(
        select(FaceEmbedding.id).where(FaceEmbedding.guest_key == face_service.build_guest_key(quiz_id, email))
    )).scalar_one_or_none()
    if enrolled is None:
        return False
    try:
        embedding, quality = await run_in_threadpool(face_service.extract_embedding, raw)
        result = await face_service.verify_guest(db, quiz_id, email, embedding, quality)
        return not result["matched"]
    except Exception:
        logger.debug("Guest face identity check skipped for session %s", session.id, exc_info=True)
        return False


async def ingest_camera_frame(db: AsyncSession, session: ProctoringSession, raw: bytes) -> dict:
    """Run one webcam frame through the detector, apply temporal confirmation
    (PROCTORING_DETECTION_CONFIRMATIONS occurrences within
    PROCTORING_DETECTION_WINDOW_SECONDS), persist evidence for any
    newly-confirmed medium/high event, and return:

        {"analysis": {...}, "confirmed_events": [...], "latest_event": ProctoringEvent | None}

    Only computes the signals the quiz's proctoring config actually asks
    for (multi_face / face_identity / object_detection) -- e.g. on a quiz
    with multi_face off, face_not_detected/multiple_faces are never even
    scored even if a frame happens to show them.

    Commits internally; session/latest_event are refreshed post-commit so
    callers can read updated risk_score/risk_level/confirmed state.
    """
    config = await resolve_session_proctoring_config(db, session)
    analysis = await run_in_threadpool(analyze_frame, raw)

    signals = []
    if config.get("multi_face", True):
        if analysis["face_count"] == 0:
            signals.append("face_not_detected")
        if analysis["face_count"] > 1:
            signals.append("multiple_faces")
    if config.get("object_detection", True) and analysis["phone_detected"]:
        signals.append("phone_detected")
    if config.get("face_identity", True) and analysis["face_count"] == 1 and await _check_face_identity(db, session, raw):
        signals.append("unknown_face")

    now = now_ist()
    window = int(os.getenv("PROCTORING_DETECTION_WINDOW_SECONDS", "15"))
    needed = int(os.getenv("PROCTORING_DETECTION_CONFIRMATIONS", "3"))
    confirmed_events = []
    newly_confirmed_items = []
    latest_item = None

    for event_type in signals:
        # Same last-occurrence anchoring fix as ingest_browser_event above.
        # This is the main reason multi_face/unknown_face signals that
        # clearly fired (visible in frame analysis) were never showing up
        # as confirmed events: with the old started_at-anchored window, any
        # face-detection hiccup (autofocus, a missed/slow frame, brief
        # camera stutter) between occurrences reset the window's anchor to
        # a brand-new row with occurrence_count=1, so a real, ongoing
        # violation that wasn't perfectly continuous across every single
        # frame could keep restarting forever without ever reaching the
        # confirmation threshold -- even though it was genuinely detected
        # multiple times.
        previous = (await db.execute(select(ProctoringEvent).where(
            ProctoringEvent.session_id == session.id,
            ProctoringEvent.event_type == event_type,
            func.coalesce(ProctoringEvent.ended_at, ProctoringEvent.started_at) >= now - timedelta(seconds=window),
        ).order_by(ProctoringEvent.started_at.desc()))).scalars().first()

        if previous:
            previous.occurrence_count += 1
            previous.ended_at = now
            previous.duration_seconds = round((now - previous.started_at).total_seconds(), 2)
            item = previous
        else:
            item = ProctoringEvent(
                session_id=session.id,
                event_type=event_type,
                confidence=analysis["phone_confidence"] if event_type == "phone_detected" else 1.0,
                severity=severity_for(event_type),
                confirmed=False,
                # occurrence_count's default=1 on the model is a DB-side
                # default -- it isn't applied to this Python object until
                # the row is actually flushed/inserted. Setting it here
                # explicitly means the occurrence_count >= needed check
                # right below works immediately for a brand-new item,
                # instead of comparing against None and raising a
                # TypeError (which silently discarded every first-time
                # camera signal -- face hidden, multi-face, phone -- since
                # the whole request/transaction failed with a 500 before
                # anything committed).
                occurrence_count=1,
                metadata_json={"source": "camera", "face_count": analysis["face_count"], "person_count": analysis["person_count"]},
            )
            db.add(item)

        latest_item = item
        if not item.confirmed and item.occurrence_count >= needed:
            item.confirmed = True
            add_event_score(session, event_type, now, thresholds=config)
            confirmed_events.append(event_type)
            if item.severity in EVIDENCE_MIN_SEVERITY:
                newly_confirmed_items.append(item)

    if newly_confirmed_items:
        # Flush so confirmed events have IDs, then attach one evidence frame
        # per newly-confirmed event. This is the only place a frame is
        # written to disk — routine/unconfirmed frames are never persisted.
        await db.flush()
        for item in newly_confirmed_items:
            evidence = save_evidence_frame(session.id, item.id, raw, evidence_type="frame", metadata={"event_type": item.event_type})
            db.add(evidence)

    await db.commit()
    if latest_item is not None:
        await db.refresh(latest_item)
    await db.refresh(session)
    return {"analysis": analysis, "confirmed_events": confirmed_events, "latest_event": latest_item}
