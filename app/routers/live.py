"""
Live quiz channels: admin creates a named (optionally password-protected)
channel wrapping an existing quiz; everyone joins the same WebSocket,
sees the live participant list, and once the admin starts it, questions
are pushed to everyone in sync with a running leaderboard.

Auth on the WebSocket reuses the same JWT scheme as /ws/admin: the access
token is passed as a query param since browsers can't set custom headers
on a WebSocket handshake.

Channel state lives in Redis (see app/live_session_manager.py), not in this
process's memory, since the app runs behind multiple gunicorn workers. Every
place below that mutates a channel follows the same shape: acquire the
channel's lock, reload the latest state, mutate it, save it, release the
lock -- then broadcast using the freshly-saved snapshot. Direct replies to
*this* connection (the one `websocket`/`_safe_send` refer to) don't need any
of that, since that socket is always local to whichever request is running.
"""
from typing import Optional

import logging
import time
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from jose import JWTError, jwt
from redis.exceptions import LockError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import ALGORITHM, SECRET_KEY, get_admin_user, get_current_user, create_access_token
from app.database import AsyncSessionLocal, get_db
from app.models.quiz import now_ist
from app.live_session_manager import (
    LiveQuestion,
    Participant,
    advance_question,
    broadcast,
    channel_lock,
    evict_other_connections,
    explain_payload,
    grade_live_answer,
    live_question_payload,
    next_connection_seq,
    send_explain_question,
    send_to_user,
    send_user_list,
    store,
    _register_local_socket,
    _unregister_local_socket,
)
from app.models.quiz import Question, Quiz
from app.models.quiz import QuizType
from app.models.user import User
from app.schemas.live import LiveChannelCreate, LiveChannelOut, LiveChannelSummary
from app.services import question_bank

logger = logging.getLogger(__name__)
_LIVE_IDENTITY_LAST: dict = {}

router = APIRouter(prefix="/live", tags=["Live Quiz"])


def _question_time(q, base: int) -> int:
    """A question's own time limit wins; otherwise the host's chosen default."""
    own = getattr(q, "time_limit_seconds", None)
    return int(own) if own else int(base)


@router.post("/channels", response_model=LiveChannelOut, status_code=201)
async def create_channel(
    data: LiveChannelCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    result = await db.execute(select(Quiz).where(Quiz.id == data.quiz_id))
    quiz = result.scalar_one_or_none()
    if not quiz:
        raise HTTPException(404, "Quiz not found")
    if quiz.quiz_type != QuizType.live.value:
        raise HTTPException(400, "Only quizzes of type 'live' can be hosted in a live channel")

    questions = await question_bank.list_quiz_questions(db, quiz.id)
    if not questions:
        raise HTTPException(400, "This quiz has no questions yet")

    # Written answers take minutes, not seconds: no hidden default is applied, so the
    # question itself must carry a time limit before it can be hosted live.
    missing = [str(i + 1) for i, q in enumerate(questions)
               if q.question_type in ("essay", "coding") and not q.time_limit_seconds]
    if missing:
        raise HTTPException(400, "Set a time limit on essay / coding question(s) " + ", ".join(missing)
                            + " (edit the question, 'Time limit') before starting this live quiz.")

    live_questions = [
        LiveQuestion(
            id=q.id,
            text=q.text,
            options=q.options,
            correct_option=q.correct_option,
            time_limit=_question_time(q, data.time_per_question),
            explanation=q.explanation,
            points=q.points,
            negative_marks=q.negative_marks,
            image_url=q.image_url,
            option_images=q.option_images or [],
            question_type=q.question_type or "multiple_choice",
            correct_options=q.correct_options or [],
            partial_scoring=bool(q.partial_scoring),
            matching_data=q.matching_data or {},
            expected_answers=q.expected_answers or [],
            case_sensitive=bool(q.case_sensitive),
        )
        for q in questions
    ]

    VALID_SCORING_MODES = {"fixed", "time_bonus", "time_penalty", "speed", "neet"}
    scoring_mode = data.scoring_mode or quiz.scoring_mode
    if scoring_mode not in VALID_SCORING_MODES:
        raise HTTPException(400, f"scoring_mode must be one of {sorted(VALID_SCORING_MODES)}")
    show_leaderboard = data.show_leaderboard if data.show_leaderboard is not None else quiz.show_leaderboard

    channel = await store.create(
        name=data.name,
        password=data.password,
        quiz_id=quiz.id,
        quiz_title=quiz.title,
        admin_user_id=admin.id,
        questions=live_questions,
        scoring_mode=scoring_mode,
        time_bonus=quiz.time_bonus,
        time_penalty=quiz.time_penalty,
        show_leaderboard=show_leaderboard,
        device_restriction=quiz.device_restriction,
        proctoring=quiz.proctoring,
    )

    linkdata = {
        "code": channel.code,
        "password": channel.password
    }
    link_token = create_access_token(linkdata)

    return LiveChannelOut(
        code=channel.code,
        name=channel.name,
        locked=bool(channel.password),
        quiz_id=quiz.id,
        quiz_title=quiz.title,
        link_token=link_token,
        scoring_mode=channel.scoring_mode,
        show_leaderboard=channel.show_leaderboard,
    )


@router.get("/channels", response_model=list[LiveChannelSummary])
async def list_channels(admin: User = Depends(get_admin_user)):
    summaries = await store.list_public()
    # Regenerate a fresh link_token for any channel THIS admin owns, so a
    # rejoin (after an exit/refresh/disconnect) can rebuild the same full
    # join link create_channel() handed out originally -- that token is
    # never persisted, so it's otherwise lost the moment the create
    # response is gone. Signing a new one is fine: verification only checks
    # the embedded code (see _verify_token's caller in live_ws), not that
    # it matches some stored value. Scoped to admin_user_id == admin.id so
    # no other admin's channel password leaks into their own channel list.
    for s in summaries:
        if s.get("admin_user_id") == admin.id:
            owned_channel = await store.get(s["code"])
            if owned_channel is not None:
                s["link_token"] = create_access_token({"code": owned_channel.code, "password": owned_channel.password})
    return summaries


@router.delete("/channels/{code}", status_code=204)
async def close_channel(code: str, admin: User = Depends(get_admin_user)):
    channel = await store.get(code)
    if channel:
        await store.remove(code)


def _verify_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None


def _validate_live_answer(question: "LiveQuestion", answer) -> bool:
    """Structural validation for one submitted `answer`, matching the shape
    grade_live_answer() (app/live_session_manager.py) expects for this
    question's type. This only rejects malformed/out-of-range payloads --
    correctness is decided separately by grade_live_answer(). Mirrors the
    shape checks app/services/question_types.py's graders do for the
    self-paced flow, adapted to a live round's LiveQuestion.
    """
    qtype = question.question_type
    if qtype in ("multiple_choice", "true_false"):
        return isinstance(answer, int) and 0 <= answer < len(question.options)
    if qtype == "multiple_select":
        return (
            isinstance(answer, list)
            and len(answer) > 0
            and all(isinstance(i, int) and 0 <= i < len(question.options) for i in answer)
        )
    if qtype == "matching":
        left = (question.matching_data or {}).get("left") or []
        right = (question.matching_data or {}).get("right") or []
        if not isinstance(answer, dict) or not answer:
            return False
        for k, v in answer.items():
            if not (str(k).isdigit() and 0 <= int(k) < len(left)):
                return False
            if not (isinstance(v, int) and 0 <= v < len(right)):
                return False
        return True
    if qtype in ("short_answer", "essay", "coding"):
        return isinstance(answer, str) and answer.strip() != ""
    return False


async def _safe_send(ws: WebSocket, data: dict):
    """send_json, but tolerant of a client that's already gone. The raw
    transport can be closed out from under us (tab closed, fast reconnect,
    React double-mount opening/closing a socket in quick succession) and
    send_json then raises a bare RuntimeError -- not a WebSocketDisconnect --
    which would otherwise crash the ASGI worker for this connection."""
    try:
        await ws.send_json(data)
    except Exception:
        pass


async def _safe_close(ws: WebSocket, code: int = 1000):
    try:
        await ws.close(code=code)
    except Exception:
        pass


async def _get_user(payload: dict) -> User | None:
    user_id = payload.get("sub")
    if user_id is None:
        return None
    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        return None
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()


@router.websocket("/ws/{code}")
async def live_ws(websocket: WebSocket, code: str, token: str = Query(...), link: Optional[str] = None):
    await websocket.accept()
    code = (code or "").strip().upper()

    # A shared invite link (/live/:code/:link_token) encodes the channel's
    # code + password in a signed token, generated once in create_channel().
    # If it decodes successfully and matches this channel, the visitor is
    # trusted to skip typing the password manually.
    link_valid = False
    if link:
        link_payload = _verify_token(link)
        if link_payload and link_payload.get("code") == code:
            link_valid = True

    payload = _verify_token(token)
    if not payload:
        await _safe_send(websocket, {"type": "error", "message": "Invalid or expired token"})
        await _safe_close(websocket, code=1008)
        return

    user = await _get_user(payload)
    if not user:
        await _safe_send(websocket, {"type": "error", "message": "User not found"})
        await _safe_close(websocket, code=1008)
        return

    channel = await store.get(code)
    if not channel:
        await _safe_send(websocket, {"type": "error", "message": "Channel not found"})
        await _safe_close(websocket)
        return

    participant: Participant | None = None
    registered_locally = False

    try:
        first_msg = await websocket.receive_json()
        if first_msg.get("type") != "join":
            await _safe_send(websocket, {"type": "error", "message": "Expected a join message first"})
            await _safe_close(websocket)
            return

        password = first_msg.get("password")
        # A valid invite link already proves the visitor has the password
        # (it's embedded in the signed token), so skip the manual check.
        if not link_valid and not channel.check_password(password):
            await _safe_send(websocket, {"type": "error", "message": "Incorrect password"})
            await _safe_close(websocket)
            return

        is_admin = user.is_admin and user.id == channel.admin_user_id

        # A new connection that already passed token + password auth for
        # this user is trusted as a legitimate reconnect (reload, tab
        # refresh, dropped wifi) -- always evict whatever connection is
        # already registered for them rather than trying to probe whether
        # it's "actually" still alive. That probe (send a ping, see if it
        # throws) is unreliable: a half-closed TCP socket can still accept
        # writes for a while, so it was sometimes rejecting genuine reloads
        # as "already connected in another tab". The old connection can be
        # on THIS worker or a different one -- evict_other_connections()
        # handles both (see its docstring for the one accepted edge case).
        conn_seq = await next_connection_seq(code, user.id)
        # Must evict BEFORE registering: registering overwrites this
        # process's own _LOCAL_SOCKETS[code][user.id] slot immediately, so
        # if eviction ran after that, the only thing left there to compare
        # against would already be this new connection itself -- see
        # evict_other_connections' docstring.
        await evict_other_connections(code, user.id, conn_seq)
        _register_local_socket(code, user.id, websocket, conn_seq)
        registered_locally = True

        try:
            async with channel_lock(code):
                fresh = await store.get(code)
                if fresh is None:
                    await _safe_send(websocket, {"type": "error", "message": "Channel not found"})
                    await _safe_close(websocket)
                    return
                existing = fresh.participants.get(user.id)
                # Score/correct-count must survive a disconnect even though
                # `existing` (the Participant object) does not -- the
                # `finally` block below pops this user out of
                # fresh.participants the instant their socket drops (e.g. a
                # dropped wifi connection, or a phone call backgrounding the
                # tab), so `existing` is None on every reconnect and reading
                # the score from it here always fell back to 0.0, silently
                # wiping a participant's progress on any reconnect mid-quiz.
                # fresh.scores/fresh.correct_counts are separate, persistent
                # maps (see LiveChannel above) that are only ever written to
                # by the "answer" handler and never cleared on disconnect --
                # they're the actual source of truth to resume from.
                prior_score = fresh.scores.get(user.id, 0.0)
                prior_correct = fresh.correct_counts.get(user.id, 0)
                # Same persistence problem applied to "ready" -- a plain
                # network blip reconnect (tab stays open, e.g. resuming
                # after a phone call) used to reset this participant to
                # unready server-side even though their client never
                # re-shows the QuizPermissions gate (see the ready-status
                # comment in LiveQuiz.jsx) and so never re-sends
                # "proctoring_ready" -- leaving the host's participant list
                # stuck on "Verifying…" forever after their first reconnect.
                # Track verified users in a separate persistent set for the
                # same reason scores/correct_counts live outside
                # `participants` above.
                prior_ready = is_admin or user.id in fresh.verified_user_ids
                answered_current = fresh.current_question_index in fresh.answered_questions.get(user.id, set())
                participant = Participant(
                    user_id=user.id,
                    username=user.username,
                    is_admin=is_admin,
                    score=prior_score,
                    answered_current=answered_current,
                    correct_count=prior_correct,
                    ready=prior_ready,
                )
                fresh.participants[user.id] = participant
                await store.save(fresh)
            channel = fresh
        except LockError:
            await _safe_send(websocket, {"type": "error", "message": "Server busy, please try rejoining"})
            await _safe_close(websocket)
            return

        await _safe_send(
            websocket,
            {
                "type": "joined",
                "channel": {
                    "code": channel.code,
                    "name": channel.name,
                    "state": channel.state,
                    "quiz_title": channel.quiz_title,
                    "device_restriction": channel.device_restriction,
                    "proctoring": channel.proctoring,
                },
                "is_admin": is_admin,
            },
        )
        await send_user_list(channel)

        # Resume mid-session: catch this participant up on whatever's showing
        # right now instead of leaving them stuck until the next question.
        if channel.state == "in_progress" and 0 <= channel.current_question_index < len(channel.questions):
            q = channel.questions[channel.current_question_index]
            if channel.phase == "results":
                if is_admin:
                    await _safe_send(
                        websocket,
                        {
                            "type": "question_ended",
                            "index": channel.current_question_index,
                            "correct_index": channel.last_correct_index,
                            "counts": channel.question_counts(channel.current_question_index),
                        },
                    )
                else:
                    await _safe_send(
                        websocket, {"type": "question_locked", "index": channel.current_question_index}
                    )
                await _safe_send(websocket, {"type": "leaderboard", "scores": channel.leaderboard_for(participant)})
            else:
                await _safe_send(
                    websocket,
                    live_question_payload(q, channel.current_question_index, len(channel.questions), channel.remaining_seconds()),
                )
        elif channel.state == "finished":
            await _safe_send(
                websocket, {"type": "quiz_ended", "final_leaderboard": channel.leaderboard_for(participant)}
            )
            if channel.phase == "explain":
                payload = explain_payload(channel)
                if payload is not None:
                    await _safe_send(websocket, payload)

        while True:
            msg = await websocket.receive_json()
            mtype = msg.get("type")

            if mtype == "start_quiz":
                if not participant.is_admin:
                    await _safe_send(
                        websocket, {"type": "error", "message": "Only the admin can start the quiz"}
                    )
                    continue
                try:
                    async with channel_lock(code):
                        fresh = await store.get(code)
                        if fresh is None or fresh.state != "waiting":
                            continue
                        fresh.state = "in_progress"
                        fresh.started_at = now_ist()
                        fresh.current_question_index = -1
                        await store.save(fresh)
                except LockError:
                    await _safe_send(websocket, {"type": "error", "message": "Server busy, try again"})
                    continue
                channel = fresh
                await broadcast(channel, {"type": "quiz_started"})
                await advance_question(code)

            elif mtype == "answer":
                if participant.is_admin:
                    await _safe_send(
                        websocket, {"type": "error", "message": "The host doesn't take the quiz"}
                    )
                    continue
                q_index = msg.get("index")
                # `answer` replaces the old MC-only `option_index` field --
                # its shape depends on question_type (see grade_live_answer
                # in app/live_session_manager.py): int for multiple_choice/
                # true_false, list[int] for multiple_select, dict for
                # matching, str for short_answer/essay. `option_index` is
                # still accepted as a fallback for a stale client mid-
                # deploy, but every current frontend sends `answer`.
                answer = msg.get("answer", msg.get("option_index"))
                try:
                    async with channel_lock(code):
                        fresh = await store.get(code)
                        if fresh is None:
                            continue
                        fresh_participant = fresh.participants.get(user.id)
                        if fresh.state != "in_progress" or fresh_participant is None or fresh_participant.answered_current:
                            continue
                        if q_index != fresh.current_question_index:
                            continue
                        question = fresh.questions[fresh.current_question_index]
                        if not _validate_live_answer(question, answer):
                            continue
                        fresh_participant.answered_current = True
                        fresh.answered_questions.setdefault(user.id, set()).add(fresh.current_question_index)
                        fresh.participant_answers.setdefault(user.id, {})[fresh.current_question_index] = answer
                        # Vote-count bars only apply to choice-based types --
                        # see the comment in advance_question().
                        if question.question_type in ("multiple_choice", "true_false", "multiple_select"):
                            counts = fresh.answer_counts.setdefault(
                                fresh.current_question_index, [0] * len(question.options)
                            )
                            picked = answer if isinstance(answer, list) else [answer]
                            for opt_idx in picked:
                                if isinstance(opt_idx, int) and 0 <= opt_idx < len(counts):
                                    counts[opt_idx] += 1
                        is_correct, _ = grade_live_answer(question, answer)
                        elapsed = time.time() - fresh.current_question_started_at
                        fresh.answer_times.setdefault(user.id, {})[fresh.current_question_index] = round(elapsed, 2)
                        # Essay/short_answer/matching don't fit the speed/
                        # time_bonus curve as naturally as MC does, but
                        # applying it uniformly keeps one scoring rule for
                        # the whole round. Essay is never "correct" (see
                        # grade_live_answer), so it always nets 0 here.
                        earned = fresh.compute_answer_points(question, is_correct, elapsed)
                        fresh_participant.score += earned
                        fresh.scores[user.id] = fresh_participant.score
                        if is_correct:
                            fresh_participant.correct_count += 1
                            fresh.correct_counts[user.id] = fresh_participant.correct_count
                        await store.save(fresh)
                except LockError:
                    await _safe_send(websocket, {"type": "error", "message": "Server busy, try again"})
                    continue
                participant = fresh_participant
                await _safe_send(websocket, {"type": "answer_ack", "correct": is_correct, "points": round(earned, 2), "seconds": round(elapsed, 2)})

            elif mtype == "start_explain":
                if not participant.is_admin:
                    await _safe_send(
                        websocket, {"type": "error", "message": "Only the admin can start the explanation"}
                    )
                    continue
                try:
                    async with channel_lock(code):
                        fresh = await store.get(code)
                        if fresh is None or fresh.state != "finished" or not fresh.questions:
                            continue
                        fresh.phase = "explain"
                        fresh.explain_index = 0
                        await store.save(fresh)
                except LockError:
                    continue
                channel = fresh
                await send_explain_question(channel)

            elif mtype in ("explain_next", "explain_prev"):
                if not participant.is_admin:
                    await _safe_send(
                        websocket, {"type": "error", "message": "Only the admin can move through the explanation"}
                    )
                    continue
                step = 1 if mtype == "explain_next" else -1
                try:
                    async with channel_lock(code):
                        fresh = await store.get(code)
                        if fresh is None or fresh.phase != "explain":
                            continue
                        new_index = fresh.explain_index + step
                        if not (0 <= new_index < len(fresh.questions)):
                            continue
                        fresh.explain_index = new_index
                        await store.save(fresh)
                except LockError:
                    continue
                channel = fresh
                await send_explain_question(channel)

            elif mtype == "leave":
                break

            elif mtype == "ping":
                # Client-side heartbeat (useLiveSocket.js, every 5s) -- its
                # watchdog only refreshes on an incoming message, so without
                # this reply it would eventually decide an idle-but-healthy
                # connection (e.g. sitting on the waiting-room screen with no
                # other activity) is dead and force a reconnect for no reason.
                await _safe_send(websocket, {"type": "pong"})

            elif mtype == "proctoring_ready":
                # Sent once by the participant's client the moment it
                # passes QuizPermissions (fullscreen/camera/ID checks) --
                # see LiveQuiz.jsx's onReady. Distinguishes "socket is open
                # but still on the permissions screen" from "actually ready
                # to take the exam" in the admin's participant list (see
                # LiveChannel.user_list()). No-op for the host, who never
                # takes the gate and is already always-ready.
                if participant.is_admin or participant.ready:
                    continue
                try:
                    async with channel_lock(code):
                        fresh = await store.get(code)
                        if fresh is None:
                            continue
                        fresh_participant = fresh.participants.get(user.id)
                        if fresh_participant is None:
                            continue
                        fresh_participant.ready = True
                        # Persist alongside the ephemeral Participant.ready
                        # flag -- see the verified_user_ids field docstring
                        # in live_session_manager.py. This is what a later
                        # reconnect's `prior_ready` lookup above reads from,
                        # since `existing`/`fresh_participant` won't exist
                        # by then.
                        fresh.verified_user_ids.add(user.id)
                        await store.save(fresh)
                except LockError:
                    continue
                channel = fresh
                participant = fresh_participant
                await send_user_list(channel)

            elif mtype == "proctoring_event":
                # Mirrors TakeQuiz/PublicTakeQuiz's proctoring event log
                # (AttemptActivity / ProctoringEvent), adapted for a live
                # round where there's no QuizAttempt row yet to attach to --
                # this just surfaces it to the host in real time instead.
                # Applies the same channel.proctoring config the client
                # itself was gated on at join time (see LiveQuiz.jsx), so a
                # participant can't manufacture events for a check that was
                # never actually enabled for this round.
                if participant.is_admin:
                    continue
                event_type = msg.get("event_type", "unknown")
                if event_type not in ("fullscreen_exited", "tab_switched", "window_blurred", "phone_detected", "multiple_faces", "face_not_detected", "unknown_face", "gaze_away", "auto_submitted"):
                    continue
                logger.info(
                    "Live channel %s: proctoring event %r from user_id=%s (%s)",
                    code, event_type, user.id, user.username,
                )
                # Keep the event on the channel so it is written to the attempt.
                try:
                    async with channel_lock(code):
                        fresh = await store.get(code)
                        if fresh is not None:
                            fresh.violations.setdefault(user.id, []).append(
                                {"type": event_type, "count": msg.get("count"), "at": time.time()}
                            )
                            await store.save(fresh)
                            channel = fresh
                except LockError:
                    pass
                if event_type == "auto_submitted":
                    # Removed for violations: save the result now. The person is
                    # leaving the channel, so the end-of-round save would miss them.
                    from app.live_session_manager import persist_live_attempts
                    await persist_live_attempts(channel, only_user_ids={user.id}, auto_submitted=True)
                    try:
                        from app.database import AsyncSessionLocal
                        from app.models.quiz import QuizAttempt
                        async with AsyncSessionLocal() as _db:
                            attempt_id = (await _db.execute(
                                select(QuizAttempt.id).where(
                                    QuizAttempt.user_id == user.id,
                                    QuizAttempt.quiz_id == channel.quiz_id,
                                ).order_by(QuizAttempt.id.desc())
                            )).scalars().first()
                        await send_to_user(channel, user.id, {"type": "removed_submitted", "attempt_id": attempt_id})
                    except Exception:
                        logger.exception("Could not notify user_id=%s of saved attempt", user.id)
                await send_to_user(channel, channel.admin_user_id, {
                    "type": "participant_violation",
                    "user_id": user.id,
                    "username": user.username,
                    "event_type": event_type,
                    "count": msg.get("count"),
                })

    except (WebSocketDisconnect, RuntimeError):
        # RuntimeError covers the transport-already-closed race (client
        # gone between message receipt and our reply going out).
        pass
    finally:
        if registered_locally:
            _unregister_local_socket(code, user.id, websocket)
        if participant is not None:
            try:
                async with channel_lock(code):
                    fresh = await store.get(code)
                    if fresh is not None and user.id in fresh.participants:
                        fresh.participants.pop(user.id, None)
                        await store.save(fresh)
                    else:
                        fresh = None
            except LockError:
                fresh = None
            if fresh is not None:
                await send_user_list(fresh)


import os
import base64
from fastapi import File, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.face import FaceEmbedding
from app.services.proctoring_ingest import analyze_frame, DetectorUnavailable


@router.post("/{code}/analyze-frame")
async def analyze_live_frame(
    code: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Stateless in-memory camera frame check for Live Quiz matching Scheduled Quiz signals."""
    channel = await store.get(code.strip().upper())
    if channel is None:
        raise HTTPException(404, "Live channel not found")
    cfg = channel.proctoring or {}
    if not cfg.get("camera"):
        return {"face_count": 0, "phone_detected": False, "signals": []}
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(400, "Frame must be JPEG, PNG, or WEBP")
    raw = await file.read()
    if not raw or len(raw) > int(os.getenv("PROCTORING_MAX_FRAME_BYTES", str(2 * 1024 * 1024))):
        raise HTTPException(413, "Frame is empty or too large")
    _t0 = time.time()
    try:
        analysis = await run_in_threadpool(analyze_frame, raw)
    except DetectorUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    _ms = int((time.time() - _t0) * 1000)
    face_count = analysis.get("face_count", 0)
    phone_detected = bool(analysis.get("phone_detected"))
    # Relay preview frame to host for live invigilation modal (best-effort)
    try:
        if channel.admin_user_id and user.id != channel.admin_user_id:
            await send_to_user(channel, channel.admin_user_id, {
                "type": "participant_frame",
                "user_id": user.id,
                "username": user.username,
                "frame": "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii"),
                "face_count": face_count,
                "phone_detected": phone_detected,
            })
    except Exception:
        pass
    signals = []
    if cfg.get("multi_face", True):
        if face_count == 0:
            signals.append("face_not_detected")
        if face_count > 1:
            signals.append("multiple_faces")
    if cfg.get("object_detection", True) and phone_detected:
        signals.append("phone_detected")
    _now = time.time()
    _identity_due = _now - _LIVE_IDENTITY_LAST.get(user.id, 0) >= 5
    if cfg.get("face_identity", True) and face_count == 1 and _identity_due:
        _LIVE_IDENTITY_LAST[user.id] = _now
        if os.getenv("FACE_IDENTITY_CHECK_ENABLED", "true").strip().lower() not in {"0", "false", "no"}:
            enrolled = (await db.execute(
                select(FaceEmbedding.id).where(FaceEmbedding.candidate_id == user.id)
            )).scalar_one_or_none()
            if enrolled is not None:
                try:
                    from app.services import face_service
                    embedding, quality = await run_in_threadpool(face_service.extract_embedding, raw)
                    result = await face_service.verify_candidate(db, user.id, embedding, quality)
                    if not result["matched"]:
                        signals.append("unknown_face")
                except Exception:
                    pass
    # Keep a few flagged frames per person (3 per signal type) as evidence. They
    # are attached to the saved result when the round ends or the person is
    # removed, so the admin sees the photos just like a scheduled quiz.
    if signals:
        try:
            from app.services.evidence_service import save_live_evidence_file
            async with channel_lock(code.strip().upper()):
                fresh = await store.get(code.strip().upper())
                if fresh is not None:
                    bucket = fresh.violations.setdefault(user.id, [])
                    changed = False
                    for sig in signals:
                        have = sum(1 for e in bucket if e.get("kind") == "evidence" and e.get("type") == sig)
                        if have < 3:
                            path = save_live_evidence_file(fresh.code, user.id, raw, sig)
                            bucket.append({"kind": "evidence", "type": sig, "evidence": path, "at": time.time()})
                            changed = True
                    if changed:
                        await store.save(fresh)
        except Exception:  # noqa: BLE001 - evidence is best effort, never block the check
            logger.exception("Could not store live evidence frame")
    return {
        "face_count": face_count,
        "phone_detected": phone_detected,
        "signals": signals,
    }
