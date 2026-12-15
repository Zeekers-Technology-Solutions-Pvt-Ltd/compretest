"""Proctoring signals + face identity verification for authenticated exam
attempts. Routine frames are analyzed in memory and discarded; only frames
behind a newly-confirmed medium/high-severity event are written to disk as
evidence (see save_evidence_frame)."""
import json
import os
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import ALGORITHM, SECRET_KEY, get_admin_user, get_current_user
from app.database import AsyncSessionLocal, get_db
from app.models.face import Evidence
from app.models.proctoring import ProctoringEvent, ProctoringSession
from app.models.quiz import Quiz, QuizAttempt, now_ist
from app.models.user import User
from app.schemas.proctoring import EvidenceOut, FrameAnalysisOut, ProctoringEventCreate, ProctoringEventOut, ProctoringSessionOut, ProctoringSessionStart
from app.schemas.face import FaceEnrollOut, FaceStatusOut, FaceVerifyOut
from app.services.risk_score import decay_score, risk_level, weight_for
from app.services.frame_detection import DetectorUnavailable, detector_readiness
from app.services import face_service
from app.services.proctoring_ingest import UnsupportedEvent, ingest_browser_event, ingest_camera_frame, resolve_session_proctoring_config
from app.services.rbac import scope_owned
from app.ai.face.arcface_service import DetectorUnavailable as FaceDetectorUnavailable, FaceQualityError, arcface_readiness

router = APIRouter(prefix="/proctoring", tags=["Proctoring"])
MAX_FACE_IMAGE_BYTES = int(os.getenv("FACE_IMAGE_MAX_BYTES", str(4 * 1024 * 1024)))
MAX_WS_FRAME_BYTES = int(os.getenv("PROCTORING_MAX_FRAME_BYTES", str(2 * 1024 * 1024)))


def session_out(item: ProctoringSession) -> ProctoringSessionOut:
    return ProctoringSessionOut(id=item.id, attempt_id=item.attempt_id, user_id=item.user_id, consented=item.consented, status=item.status, current_risk_score=item.current_risk_score, risk_level=item.risk_level, started_at=item.started_at, ended_at=item.ended_at)


def event_out(item: ProctoringEvent) -> ProctoringEventOut:
    return ProctoringEventOut(id=item.id, session_id=item.session_id, event_type=item.event_type, confidence=item.confidence, severity=item.severity, started_at=item.started_at, ended_at=item.ended_at, duration_seconds=item.duration_seconds, occurrence_count=item.occurrence_count, confirmed=item.confirmed, metadata=item.metadata_json or {}, risk_weight=weight_for(item.event_type))


async def own_session(session_id: int, db: AsyncSession, user: User) -> ProctoringSession:
    item = (await db.execute(select(ProctoringSession).where(ProctoringSession.id == session_id, ProctoringSession.user_id == user.id))).scalar_one_or_none()
    if not item:
        raise HTTPException(404, "Proctoring session not found")
    return item


@router.get("/admin/detector-status")
async def detector_status(_: User = Depends(get_admin_user)):
    """Admin-only setup diagnostic; never exposes a filesystem path."""
    return detector_readiness()


@router.get("/admin/face-detector-status")
async def face_detector_status(_: User = Depends(get_admin_user)):
    return arcface_readiness()


async def _read_face_image(file: UploadFile) -> bytes:
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(400, "Image must be JPEG, PNG, or WEBP")
    raw = await file.read()
    if not raw or len(raw) > MAX_FACE_IMAGE_BYTES:
        raise HTTPException(413, "Image is empty or too large")
    return raw


@router.post("/face/enroll", response_model=FaceEnrollOut)
async def enroll_face(file: UploadFile = File(...), db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Candidate enrolls their own reference photo. Admins never enroll on
    someone else's behalf here — identity is taken from the auth token, not
    a client-supplied candidate_id, so one candidate can't overwrite another's
    embedding."""
    raw = await _read_face_image(file)
    try:
        embedding, quality = await run_in_threadpool(face_service.extract_embedding, raw)
    except FaceDetectorUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except FaceQualityError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        return await face_service.enroll_candidate(db, current_user.id, embedding, quality)
    except (face_service.EncryptionKeyMissing, ValueError) as exc:
        # An unset / malformed FACE_EMBEDDING_KEY used to surface as a bare 500
        # ("Upload failed"). Say what is actually wrong.
        raise HTTPException(
            500,
            "Face verification is not configured correctly on the server (FACE_EMBEDDING_KEY is missing or invalid). "
            "Please contact your administrator.",
        ) from exc


@router.post("/face/verify", response_model=FaceVerifyOut)
async def verify_face(file: UploadFile = File(...), db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    raw = await _read_face_image(file)
    try:
        embedding, quality = await run_in_threadpool(face_service.extract_embedding, raw)
    except FaceDetectorUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except FaceQualityError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        return await face_service.verify_candidate(db, current_user.id, embedding, quality)
    except FaceQualityError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/face/status/{candidate_id}", response_model=FaceStatusOut)
async def face_status(candidate_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    if candidate_id != current_user.id and not current_user.is_admin:
        raise HTTPException(403, "Not authorized to view this candidate's enrollment status")
    return await face_service.get_status(db, candidate_id)


@router.post("/sessions/start", response_model=ProctoringSessionOut, status_code=201)
async def start_session(data: ProctoringSessionStart, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    if not data.consent:
        raise HTTPException(400, "Explicit consent is required to enable activity monitoring")
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == data.attempt_id, QuizAttempt.user_id == current_user.id))).scalar_one_or_none()
    if not attempt or attempt.submitted:
        raise HTTPException(404, "Active attempt not found")
    existing = (await db.execute(select(ProctoringSession).where(ProctoringSession.attempt_id == attempt.id))).scalar_one_or_none()
    if existing:
        return session_out(existing)
    item = ProctoringSession(attempt_id=attempt.id, user_id=current_user.id, consented=True)
    db.add(item)
    await db.commit(); await db.refresh(item)
    return session_out(item)


@router.post("/sessions/{session_id}/events", response_model=ProctoringEventOut, status_code=201)
async def record_event(session_id: int, data: ProctoringEventCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    session = await own_session(session_id, db, current_user)
    if session.status != "active":
        raise HTTPException(409, "Proctoring session is not active")
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == session.attempt_id, QuizAttempt.user_id == current_user.id))).scalar_one_or_none()
    if not attempt or attempt.submitted:
        raise HTTPException(409, "The exam attempt has ended")
    try:
        item = await ingest_browser_event(db, session, data.event_type, data.metadata)
    except UnsupportedEvent as exc:
        raise HTTPException(400, str(exc)) from exc
    return event_out(item)


@router.post("/sessions/{session_id}/frames", response_model=FrameAnalysisOut)
async def analyze_camera_frame(session_id: int, file: UploadFile = File(...), db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Analyze one consented camera frame in memory. The frame itself is only
    written to disk if it triggers a newly-confirmed medium/high-severity
    event (see EVIDENCE_MIN_SEVERITY below); routine frames are discarded."""
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(400, "Frame must be JPEG, PNG, or WEBP")
    raw = await file.read()
    if not raw or len(raw) > int(os.getenv("PROCTORING_MAX_FRAME_BYTES", str(2 * 1024 * 1024))):
        raise HTTPException(413, "Frame is empty or too large")
    session = await own_session(session_id, db, current_user)
    attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == session.attempt_id, QuizAttempt.user_id == current_user.id))).scalar_one_or_none()
    if session.status != "active" or not attempt or attempt.submitted:
        raise HTTPException(409, "The exam attempt has ended")
    try:
        result = await ingest_camera_frame(db, session, raw)
    except DetectorUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return FrameAnalysisOut(**result["analysis"], confirmed_events=result["confirmed_events"])


@router.post("/sessions/{session_id}/end", response_model=ProctoringSessionOut)
async def end_session(session_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = await own_session(session_id, db, current_user)
    if item.status == "active":
        config = await resolve_session_proctoring_config(db, item)
        now = now_ist(); item.current_risk_score = round(decay_score(item.current_risk_score or 0, item.last_score_at, now), 2); item.risk_level = risk_level(item.current_risk_score, config); item.status = "ended"; item.ended_at = now
        await db.commit(); await db.refresh(item)
    return session_out(item)


@router.get("/sessions/{session_id}", response_model=ProctoringSessionOut)
async def get_session(session_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    return session_out(await own_session(session_id, db, current_user))


@router.get("/sessions/{session_id}/risk", response_model=ProctoringSessionOut)
async def get_risk(session_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = await own_session(session_id, db, current_user)
    if item.status == "active":
        config = await resolve_session_proctoring_config(db, item)
        now = now_ist(); item.current_risk_score = round(decay_score(item.current_risk_score or 0, item.last_score_at, now), 2); item.risk_level = risk_level(item.current_risk_score, config); item.last_score_at = now; await db.commit(); await db.refresh(item)
    return session_out(item)


@router.get("/sessions/{session_id}/events", response_model=list[ProctoringEventOut])
async def get_events(session_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    await own_session(session_id, db, current_user)
    rows = (await db.execute(select(ProctoringEvent).where(ProctoringEvent.session_id == session_id).order_by(ProctoringEvent.started_at))).scalars().all()
    return [event_out(row) for row in rows if row.confirmed]


@router.get("/admin/sessions/{session_id}", response_model=ProctoringSessionOut)
async def admin_session(session_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_admin_user)):
    item = (await db.execute(select(ProctoringSession).where(ProctoringSession.id == session_id))).scalar_one_or_none()
    if not item: raise HTTPException(404, "Proctoring session not found")
    return session_out(item)


@router.get("/admin/attempts/{attempt_id}", response_model=ProctoringSessionOut)
async def admin_attempt_session(attempt_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_admin_user)):
    item = (await db.execute(select(ProctoringSession).where(ProctoringSession.attempt_id == attempt_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(404, "No integrity session was recorded for this attempt")
    return session_out(item)


@router.get("/admin/attempts/{attempt_id}/events", response_model=list[ProctoringEventOut])
async def admin_attempt_events(attempt_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_admin_user)):
    session = (await db.execute(select(ProctoringSession).where(ProctoringSession.attempt_id == attempt_id))).scalar_one_or_none()
    if not session:
        raise HTTPException(404, "No integrity session was recorded for this attempt")
    rows = (await db.execute(select(ProctoringEvent).where(ProctoringEvent.session_id == session.id).order_by(ProctoringEvent.started_at))).scalars().all()
    return [event_out(row) for row in rows if row.confirmed]


async def _admin_owned_attempt_session(attempt_id: int, db: AsyncSession, admin: User) -> ProctoringSession:
    """Same ownership rule as every other admin-facing attempt lookup (see
    scope_owned in app/services/rbac.py): an org Admin can review any
    attempt in their organization, a Manager only attempts on quizzes they
    own. Prevents a Manager from pulling another manager's evidence
    frames by guessing/enumerating attempt ids."""
    owned_attempt = (await db.execute(
        scope_owned(
            select(QuizAttempt.id).join(Quiz, Quiz.id == QuizAttempt.quiz_id).where(QuizAttempt.id == attempt_id),
            Quiz,
            admin,
        )
    )).scalar_one_or_none()
    if not owned_attempt:
        raise HTTPException(404, "Attempt not found")
    session = (await db.execute(select(ProctoringSession).where(ProctoringSession.attempt_id == attempt_id))).scalar_one_or_none()
    if not session:
        raise HTTPException(404, "No integrity session was recorded for this attempt")
    return session


@router.get("/admin/attempts/{attempt_id}/evidence", response_model=list[EvidenceOut])
async def admin_attempt_evidence(
    attempt_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    """Every captured evidence frame for this attempt's proctoring session
    -- one row per confirmed medium/high-severity event that had a frame
    behind it (see save_evidence_frame in app/services/evidence_service.py;
    routine/unconfirmed frames were never written to disk in the first
    place, so this is the complete set there is to review). Ordered
    newest-first so the most recent flags surface at the top of the
    review panel. `image_url` on each item points at
    GET /admin/evidence/{id}/image below -- fetch it with the admin's own
    auth token (see AdminMonitor.jsx), never as a bare/public URL.
    """
    session = await _admin_owned_attempt_session(attempt_id, db, admin)
    rows = (await db.execute(
        select(Evidence, ProctoringEvent.event_type)
        .outerjoin(ProctoringEvent, ProctoringEvent.id == Evidence.event_id)
        .where(Evidence.session_id == session.id)
        .order_by(Evidence.captured_at.desc())
    )).all()
    return [
        EvidenceOut(
            id=ev.id, session_id=ev.session_id, event_id=ev.event_id, event_type=event_type,
            evidence_type=ev.evidence_type, captured_at=ev.captured_at, metadata=ev.metadata_json or {},
            image_url=f"/proctoring/admin/evidence/{ev.id}/image",
        )
        for ev, event_type in rows
    ]


@router.get("/admin/evidence/{evidence_id}/image")
async def admin_evidence_image(
    evidence_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    """Streams the actual captured JPEG for one evidence row. Never a
    public/static file URL -- ownership is re-checked here from the
    evidence row's own session/attempt/quiz chain (same scope_owned rule
    as admin_attempt_evidence above), so this can't be used to fetch
    another organization's/manager's evidence by guessing sequential ids.
    """
    evidence = (await db.execute(select(Evidence).where(Evidence.id == evidence_id))).scalar_one_or_none()
    if not evidence:
        raise HTTPException(404, "Evidence not found")
    session = (await db.execute(select(ProctoringSession).where(ProctoringSession.id == evidence.session_id))).scalar_one_or_none()
    if not session:
        raise HTTPException(404, "Evidence not found")
    owned_attempt = (await db.execute(
        scope_owned(
            select(QuizAttempt.id).join(Quiz, Quiz.id == QuizAttempt.quiz_id).where(QuizAttempt.id == session.attempt_id),
            Quiz,
            admin,
        )
    )).scalar_one_or_none()
    if not owned_attempt:
        raise HTTPException(404, "Evidence not found")
    if not os.path.isfile(evidence.file_path):
        raise HTTPException(404, "Evidence file is no longer available on disk")
    return FileResponse(evidence.file_path, media_type="image/jpeg")


# Real-time WebSocket channel. Browsers can't set an Authorization header on
# a WebSocket upgrade, so the JWT goes in a query param (same pattern as
# /ws/admin in app/routers/ws.py). Each inbound message is either a binary
# frame (JPEG webcam frame, run through ingest_camera_frame) or a text frame
# (JSON event report, run through ingest_browser_event) - both share the
# same temporal-confirmation logic as the REST endpoints. After each message
# the server pushes back current risk_score/risk_level and the latest event.

def _verify_ws_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None


@router.websocket("/ws/{session_id}")
async def proctoring_ws(websocket: WebSocket, session_id: int, token: str = Query(...)):
    payload = _verify_ws_token(token)
    if not payload:
        await websocket.close(code=1008)
        return
    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError):
        await websocket.close(code=1008)
        return

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user:
            await websocket.close(code=1008)
            return
        session = (await db.execute(select(ProctoringSession).where(ProctoringSession.id == session_id, ProctoringSession.user_id == user.id))).scalar_one_or_none()
        if not session:
            await websocket.close(code=4404)
            return

    await websocket.accept()
    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break

            async with AsyncSessionLocal() as db:
                session = (await db.execute(select(ProctoringSession).where(ProctoringSession.id == session_id))).scalar_one_or_none()
                attempt = (await db.execute(select(QuizAttempt).where(QuizAttempt.id == session.attempt_id))).scalar_one_or_none() if session else None
                if not session or session.status != "active" or not attempt or attempt.submitted:
                    await websocket.send_json({"type": "error", "message": "Proctoring session is not active"})
                    continue

                raw_bytes = message.get("bytes")
                raw_text = message.get("text")

                try:
                    if raw_bytes is not None:
                        if not raw_bytes or len(raw_bytes) > MAX_WS_FRAME_BYTES:
                            await websocket.send_json({"type": "error", "message": "Frame is empty or too large"})
                            continue
                        result = await ingest_camera_frame(db, session, raw_bytes)
                        latest = result["latest_event"]
                        await websocket.send_json({
                            "session_id": session.id,
                            "risk_score": session.current_risk_score,
                            "risk_level": session.risk_level,
                            "latest_event": {"type": latest.event_type, "confidence": latest.confidence, "confirmed": latest.confirmed} if latest else None,
                            "analysis": result["analysis"],
                        })
                    elif raw_text is not None:
                        try:
                            body = json.loads(raw_text)
                        except ValueError:
                            await websocket.send_json({"type": "error", "message": "Invalid JSON payload"})
                            continue
                        event_type = str(body.get("event_type", "")).strip()
                        metadata = body.get("metadata") or {}
                        if not event_type:
                            await websocket.send_json({"type": "error", "message": "event_type is required"})
                            continue
                        try:
                            item = await ingest_browser_event(db, session, event_type, metadata)
                        except UnsupportedEvent as exc:
                            await websocket.send_json({"type": "error", "message": str(exc)})
                            continue
                        await websocket.send_json({
                            "session_id": session.id,
                            "risk_score": session.current_risk_score,
                            "risk_level": session.risk_level,
                            "latest_event": {"type": item.event_type, "confidence": item.confidence, "confirmed": item.confirmed},
                        })
                except DetectorUnavailable as exc:
                    await websocket.send_json({"type": "error", "message": str(exc)})
                except ValueError as exc:
                    await websocket.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        pass
