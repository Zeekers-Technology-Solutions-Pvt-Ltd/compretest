"""
Live quiz channel state, now shared across worker processes via Redis
instead of living only in this process's memory.

--- Why this file looks the way it does ---

This app runs behind gunicorn with multiple worker processes (see the
dockerfile's `-w` flag). Each worker is a completely separate OS process
with its own Python memory. The original version of this file kept every
live channel in a plain `Dict[str, LiveChannel]` -- fine with one worker,
broken with several: a channel created by one request could be invisible to
the very next request if gunicorn happened to route it to a different
worker ("Channel not found"), the admin's channel list would appear/vanish
across refreshes depending on which worker answered it, and two sockets for
the same channel on different workers each only knew about their own
worker's participants.

The fix has two independent parts:

1. STATE lives in Redis (app/redis_client.py), not in a local dict. Every
   mutation (join, answer, start_quiz, advance to the next question, ...)
   follows the same pattern: acquire a per-channel Redis lock, load the
   current LiveChannel from Redis, mutate the in-memory copy, save it back,
   release the lock -- then do any broadcasting *outside* the lock using the
   snapshot just saved. `LiveChannel` (and `Participant`) are still the same
   plain dataclasses as before; the difference is nothing holds a live
   reference to "the" channel object anymore, since there's no longer a
   single process where such a reference would be meaningful. `store.get()`
   / `store.save()` / `store.create()` / `store.remove()` / `store.list_public()`
   are now all async Redis round-trips instead of dict lookups.

2. DELIVERY (getting a message to a specific participant's actual open
   WebSocket) can no longer assume that socket lives in this process. Each
   worker keeps a small process-local registry (`_LOCAL_SOCKETS`) of the
   WebSockets it's physically holding for each channel code. Broadcasting a
   message publishes it to a per-channel Redis Pub/Sub channel; every worker
   process subscribes to that channel (see `_subscriber_loop`) and, on
   receipt, delivers to whichever of the intended recipients happen to be in
   ITS OWN local registry. A worker with no local participants for that
   channel just no-ops on the message. This is the same broadcast-via-
   pub/sub pattern the sibling quiz_app project already uses.

`Participant` no longer carries a `ws` field, since a Participant now
represents a row of *shared* state (username, score, answered_current, ...)
that any worker might load, not "a socket this process can write to". The
raw WebSocket for the connection this process is currently handling is
passed around separately in app/routers/live.py instead.

The asyncio question-timer (`_run_question_timer`) still just lives wherever
`advance_question()` happened to run -- typically whichever worker is
holding the admin's socket when they hit "Start quiz", since that's the
request that kicks off the very first `advance_question()` call, and each
subsequent one is scheduled by that same coroutine's own `asyncio.sleep`
rather than triggered by a fresh incoming request. That's fine: nothing
requires the timer to migrate between processes, only that its *effects*
(the state change + the resulting broadcast) reach every worker, which the
Redis-backed save + Pub/Sub broadcast already guarantees.
"""

import asyncio
import contextlib
import dataclasses
import json
import logging
import secrets
import string
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from redis.exceptions import LockError
from sqlalchemy import select, func

from app.database import AsyncSessionLocal
from app.models.quiz import Quiz, QuizAttempt, now_ist
from app.redis_client import redis_client

logger = logging.getLogger(__name__)


CODE_ALPHABET = "".join(c for c in string.ascii_uppercase + string.digits if c not in "0O1IL")

# How long a channel's Redis state survives with no activity before it's
# auto-expired. Refreshed on every save(), so this only bites an abandoned
# channel nobody ever closed via DELETE /live/channels/{code}. Generous on
# purpose -- a live round plus its post-quiz explanation walkthrough
# shouldn't realistically run anywhere near this long.
CHANNEL_TTL_SECONDS = 12 * 60 * 60

_INDEX_KEY = "live:index"


def _gen_code(n: int = 6) -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(n))


def _state_key(code: str) -> str:
    return f"live:{code}:state"


def _lock_key(code: str) -> str:
    return f"live:{code}:lock"


def _events_key(code: str) -> str:
    return f"live:{code}:events"


@dataclass
class LiveQuestion:
    id: int
    text: str
    options: List[str]
    correct_option: Optional[int]
    time_limit: int = 20
    explanation: Optional[str] = None

    points: float = 1.0
    negative_marks: float = 0.0

    image_url: Optional[str] = None
    option_images: List[Optional[str]] = field(default_factory=list)

    question_type: str = "multiple_choice"
    correct_options: List[int] = field(default_factory=list)
    partial_scoring: bool = False
    matching_data: Dict = field(default_factory=dict)
    expected_answers: List[str] = field(default_factory=list)
    case_sensitive: bool = False


def grade_live_answer(question: "LiveQuestion", given) -> Tuple[bool, float]:
    qtype = question.question_type
    if qtype in ("multiple_choice", "true_false"):
        is_correct = isinstance(given, int) and given == question.correct_option
        return is_correct, (question.points if is_correct else -float(question.negative_marks or 0))
    if qtype == "multiple_select":
        if not isinstance(given, list) or not given:
            return False, 0.0
        given_set, correct_set = set(given), set(question.correct_options or [])
        if given_set == correct_set:
            return True, question.points
        if question.partial_scoring and correct_set:
            right = len(given_set & correct_set)
            wrong = len(given_set - correct_set)
            fraction = max(0, right - wrong) / len(correct_set)
            return False, round(question.points * fraction, 2)
        return False, -float(question.negative_marks or 0)
    if qtype == "matching":
        mapping = (question.matching_data or {}).get("correct_mapping") or {}
        if not isinstance(given, dict) or not given or not mapping:
            return False, 0.0
        given_norm = {str(k): v for k, v in given.items()}
        mapping_norm = {str(k): v for k, v in mapping.items()}
        if given_norm == mapping_norm:
            return True, question.points
        return False, -float(question.negative_marks or 0)
    if qtype == "short_answer":
        if not isinstance(given, str) or not given.strip():
            return False, 0.0
        candidate = given if question.case_sensitive else given.strip().lower()
        for expected in (question.expected_answers or []):
            target = expected if question.case_sensitive else expected.strip().lower()
            if candidate == target:
                return True, question.points
        return False, -float(question.negative_marks or 0)
    if qtype in ("essay", "coding"):
        # Always manually reviewed — never auto-graded, never contributes
        # to the live score. Answering still counts as "answered" though.
        return False, 0.0
    return False, 0.0


def live_question_payload(q: "LiveQuestion", index: int, total: int, time_limit: int) -> dict:
    payload = {
        "type": "question",
        "index": index,
        "total": total,
        "id": q.id,
        "text": q.text,
        "question_type": q.question_type,
        "options": q.options,
        "image_url": q.image_url,
        "option_images": q.option_images,
        "time_limit": time_limit,
    }
    if q.question_type == "matching":
        payload["matching_data"] = {
            "left": (q.matching_data or {}).get("left") or [],
            "right": (q.matching_data or {}).get("right") or [],
        }
    return payload


@dataclass
class Participant:
    """A row of *shared* per-user state for one channel. Deliberately has no
    `ws` field -- see the module docstring. Whichever worker is physically
    holding this user's socket right now looks it up in that worker's own
    `_LOCAL_SOCKETS`, keyed by (code, user_id), not on this object."""
    user_id: int
    username: str
    is_admin: bool = False
    score: float = 0.0
    answered_current: bool = False
    correct_count: int = 0
    # True once this participant has passed the QuizPermissions gate
    # (fullscreen/camera/ID checks) -- see LiveQuiz.jsx. A raw WS join
    # alone used to make a student show up as "connected" in the admin's
    # participant list even though they hadn't finished (or hadn't even
    # started) verification yet. Always True for the host, who never takes
    # the gate.
    ready: bool = False


@dataclass
class LiveChannel:
    code: str
    name: str
    password: Optional[str]
    quiz_id: int
    quiz_title: str
    admin_user_id: int
    questions: List[LiveQuestion] = field(default_factory=list)
    participants: Dict[int, Participant] = field(default_factory=dict)
    state: str = "waiting"
    phase: str = "idle"
    current_question_index: int = -1
    current_question_started_at: float = 0.0
    last_correct_index: Optional[int] = None
    answer_counts: Dict[int, List[int]] = field(default_factory=dict)
    explain_index: int = -1
    scores: Dict[int, float] = field(default_factory=dict)
    correct_counts: Dict[int, int] = field(default_factory=dict)
    # Proctoring events per participant: {user_id: [{"type", "count", "at"}]}.
    # Kept on the channel so they survive until the attempt row is written.
    violations: Dict[int, List[dict]] = field(default_factory=dict)
    answered_questions: Dict[int, set] = field(default_factory=dict)
    answer_times: Dict[int, Dict[int, float]] = field(default_factory=dict)
    scoring_mode: str = "fixed"
    time_bonus: float = 0.0
    time_penalty: float = 0.0
    show_leaderboard: bool = True
    device_restriction: Dict[str, bool] = field(default_factory=lambda: {"desktop": True, "tablet": True, "mobile": True})
    # Effective, fully-resolved proctoring config for the quiz this channel
    # wraps -- see app/services/proctoring_config.py. Snapshotted once at
    # create_channel() time (same pattern as device_restriction above) so
    # every participant in this round sees the same rules even if the
    # admin edits the quiz's security_settings mid-round. Shape matches
    # Quiz.proctoring exactly: {camera, fullscreen, tab_switch_detect,
    # tab_switch_limit, multi_monitor, multi_face, object_detection,
    # face_identity, warn_threshold, auto_submit_threshold, mode}.
    proctoring: Dict[str, Any] = field(default_factory=dict)
    started_at: Optional[datetime] = None
    participant_answers: Dict[int, Dict[int, Any]] = field(default_factory=dict)
    # user_ids who have ever passed the QuizPermissions gate in THIS
    # channel (fullscreen/camera/ID checks) -- see the "proctoring_ready"
    # handler in app/routers/live.py. Persistent and never cleared on
    # disconnect, unlike Participant.ready (which lives on the ephemeral
    # Participant object that gets popped from `participants` the instant
    # a socket drops -- see live_ws()'s `finally` block). Without this,
    # a participant who reconnects after a dropped call/wifi blip -- whose
    # client-side `proctoringReady` state never resets and so never
    # re-sends "proctoring_ready" -- would show as permanently stuck on
    # "Verifying…" in the host's participant list after their first
    # reconnect, even though they'd already passed the gate.
    verified_user_ids: set = field(default_factory=set)

    def check_password(self, password: Optional[str]) -> bool:
        if not self.password:
            return True
        return password == self.password

    def remaining_seconds(self) -> int:
        if self.current_question_index < 0 or self.current_question_index >= len(self.questions):
            return 0
        q = self.questions[self.current_question_index]
        elapsed = time.time() - self.current_question_started_at
        return max(1, int(q.time_limit - elapsed))

    def user_list(self):
        return [
            {
                "user_id": p.user_id,
                "username": p.username,
                "is_admin": p.is_admin,
                "score": round(p.score, 2),
                "ready": p.ready,
            }
            for p in self.participants.values()
        ]

    def leaderboard(self):
        return sorted(
            (
                {"username": p.username, "score": round(p.score, 2), "correct_answers": p.correct_count}
                for p in self.participants.values()
                if not p.is_admin
            ),
            key=lambda x: x["score"],
            reverse=True,
        )

    def leaderboard_for(self, participant: Optional["Participant"]):
        if participant is not None and participant.is_admin:
            return self.leaderboard()
        if not self.show_leaderboard:
            return []
        return self.leaderboard()

    def admin_participant(self) -> Optional["Participant"]:
        return self.participants.get(self.admin_user_id)

    def question_counts(self, index: int) -> List[int]:
        if index < 0 or index >= len(self.questions):
            return []
        q = self.questions[index]
        return self.answer_counts.get(index, [0] * len(q.options))

    def question_answer_times(self, index: int) -> List[dict]:
        """Per-participant seconds-to-answer for one question, host-facing
        only (see question_ended/explain_question payloads). Excludes the
        host itself, same as leaderboard()."""
        return [
            {"username": p.username, "seconds": self.answer_times.get(uid, {}).get(index)}
            for uid, p in self.participants.items()
            if not p.is_admin
        ]

    def average_answer_time(self, index: int) -> Optional[float]:
        recorded = [t["seconds"] for t in self.question_answer_times(index) if t["seconds"] is not None]
        if not recorded:
            return None
        return round(sum(recorded) / len(recorded), 2)

    def compute_answer_points(self, question: "LiveQuestion", is_correct: bool, elapsed_seconds: float) -> float:
        """Points for one answer, honoring this channel's scoring_mode
        (mirrors Quiz.scoring_mode — see app/services/question_types.py for
        the equivalent self-paced logic). Wrong answers always cost
        `negative_marks` regardless of mode, matching the self-paced
        graders. `elapsed_seconds` is time since the question was shown;
        only used by the time_bonus/time_penalty/speed modes.

        "neet" is the one exception to all of the above: a flat +1 for a
        correct answer / -1 for a wrong one (the classic NEET/competitive-
        exam negative-marking scheme), ignoring this question's own
        points/negative_marks entirely and untouched by time -- so it's
        handled first, before anything else here even looks at `question`.
        """
        if self.scoring_mode == "neet":
            return 1.0 if is_correct else -1.0
        if not is_correct:
            return -float(question.negative_marks or 0)
        base = float(question.points or 0)
        if question.time_limit <= 0:
            return base
        if self.scoring_mode == "speed":
            fraction = max(0.0, min(1.0, elapsed_seconds / question.time_limit))
            factor = max(0.1, 1 - 0.9 * fraction)
            return round(base * factor, 4)
        if self.scoring_mode not in ("time_bonus", "time_penalty"):
            return base
        remaining_fraction = max(0.0, min(1.0, (question.time_limit - elapsed_seconds) / question.time_limit))
        if self.scoring_mode == "time_bonus":
            bonus = base * self.time_bonus * remaining_fraction * question.time_limit
            return base + bonus
        elapsed_fraction = 1 - remaining_fraction
        penalty = base * self.time_penalty * elapsed_fraction * question.time_limit
        return max(0.0, base - penalty)


# --------------------------------------------------------------------------
# Serialization -- LiveChannel <-> JSON. Redis only stores text, and this is
# the one place that has to know about every field so nothing silently goes
# missing on a round-trip.
# --------------------------------------------------------------------------

def _serialize_channel(c: LiveChannel) -> dict:
    return {
        "code": c.code,
        "name": c.name,
        "password": c.password,
        "quiz_id": c.quiz_id,
        "quiz_title": c.quiz_title,
        "admin_user_id": c.admin_user_id,
        "questions": [dataclasses.asdict(q) for q in c.questions],
        "participants": {
            str(uid): {
                "user_id": p.user_id,
                "username": p.username,
                "is_admin": p.is_admin,
                "score": p.score,
                "answered_current": p.answered_current,
                "correct_count": p.correct_count,
                "ready": p.ready,
            }
            for uid, p in c.participants.items()
        },
        "state": c.state,
        "phase": c.phase,
        "current_question_index": c.current_question_index,
        "current_question_started_at": c.current_question_started_at,
        "last_correct_index": c.last_correct_index,
        "answer_counts": {str(k): v for k, v in c.answer_counts.items()},
        "explain_index": c.explain_index,
        "scores": {str(k): v for k, v in c.scores.items()},
        "correct_counts": {str(k): v for k, v in c.correct_counts.items()},
        "violations": {str(k): v for k, v in c.violations.items()},
        "answered_questions": {str(k): sorted(v) for k, v in c.answered_questions.items()},
        "answer_times": {str(k): {str(qi): t for qi, t in v.items()} for k, v in c.answer_times.items()},
        "scoring_mode": c.scoring_mode,
        "time_bonus": c.time_bonus,
        "time_penalty": c.time_penalty,
        "show_leaderboard": c.show_leaderboard,
        "device_restriction": c.device_restriction,
        "proctoring": c.proctoring,
        "started_at": c.started_at.isoformat() if c.started_at else None,
        "participant_answers": {
            str(k): {str(qi): a for qi, a in v.items()} for k, v in c.participant_answers.items()
        },
        "verified_user_ids": sorted(c.verified_user_ids),
    }


def _deserialize_channel(data: dict) -> LiveChannel:
    questions = [LiveQuestion(**q) for q in data.get("questions", [])]
    participants = {
        int(uid): Participant(
            user_id=p["user_id"],
            username=p["username"],
            is_admin=p["is_admin"],
            score=p["score"],
            answered_current=p["answered_current"],
            correct_count=p["correct_count"],
            ready=p.get("ready", False),
        )
        for uid, p in (data.get("participants") or {}).items()
    }
    started_at = data.get("started_at")
    return LiveChannel(
        code=data["code"],
        name=data["name"],
        password=data.get("password"),
        quiz_id=data["quiz_id"],
        quiz_title=data["quiz_title"],
        admin_user_id=data["admin_user_id"],
        questions=questions,
        participants=participants,
        state=data.get("state", "waiting"),
        phase=data.get("phase", "idle"),
        current_question_index=data.get("current_question_index", -1),
        current_question_started_at=data.get("current_question_started_at", 0.0),
        last_correct_index=data.get("last_correct_index"),
        answer_counts={int(k): v for k, v in (data.get("answer_counts") or {}).items()},
        explain_index=data.get("explain_index", -1),
        scores={int(k): v for k, v in (data.get("scores") or {}).items()},
        correct_counts={int(k): v for k, v in (data.get("correct_counts") or {}).items()},
        violations={int(k): v for k, v in (data.get("violations") or {}).items()},
        answered_questions={int(k): set(v) for k, v in (data.get("answered_questions") or {}).items()},
        answer_times={
            int(k): {int(qi): t for qi, t in v.items()} for k, v in (data.get("answer_times") or {}).items()
        },
        scoring_mode=data.get("scoring_mode", "fixed"),
        time_bonus=data.get("time_bonus", 0.0),
        time_penalty=data.get("time_penalty", 0.0),
        show_leaderboard=data.get("show_leaderboard", True),
        device_restriction=data.get("device_restriction") or {"desktop": True, "tablet": True, "mobile": True},
        proctoring=data.get("proctoring") or {},
        started_at=datetime.fromisoformat(started_at) if started_at else None,
        participant_answers={
            int(k): {int(qi): a for qi, a in v.items()} for k, v in (data.get("participant_answers") or {}).items()
        },
        verified_user_ids=set(int(uid) for uid in (data.get("verified_user_ids") or [])),
    )


def channel_lock(code: str):
    """Per-channel distributed mutex. Every mutation (join/answer/start/
    advance/explain-nav) does: `async with channel_lock(code): load, mutate,
    save`, then broadcasts *outside* the lock using the saved snapshot. Kept
    short/cheap on purpose -- no DB or network I/O happens inside it other
    than the Redis get/set themselves, so contention should be a non-issue
    even with many students answering at once."""
    return redis_client.lock(_lock_key(code), timeout=15, blocking_timeout=10)


class LiveChannelStore:
    async def create(
        self,
        name: str,
        password: Optional[str],
        quiz_id: int,
        quiz_title: str,
        admin_user_id: int,
        questions: List[LiveQuestion],
        scoring_mode: str = "fixed",
        time_bonus: float = 0.0,
        time_penalty: float = 0.0,
        show_leaderboard: bool = True,
        device_restriction: Optional[Dict[str, bool]] = None,
        proctoring: Optional[Dict[str, Any]] = None,
    ) -> LiveChannel:
        code = _gen_code()
        while await redis_client.exists(_state_key(code)):
            code = _gen_code()
        channel = LiveChannel(
            code=code,
            name=name,
            password=password or None,
            quiz_id=quiz_id,
            quiz_title=quiz_title,
            admin_user_id=admin_user_id,
            questions=questions,
            scoring_mode=scoring_mode,
            time_bonus=time_bonus,
            time_penalty=time_penalty,
            show_leaderboard=show_leaderboard,
            device_restriction=device_restriction or {"desktop": True, "tablet": True, "mobile": True},
            proctoring=proctoring or {},
        )
        await self.save(channel)
        await redis_client.sadd(_INDEX_KEY, code)
        return channel

    async def get(self, code: str) -> Optional[LiveChannel]:
        code = (code or "").strip().upper()
        if not code:
            return None
        raw = await redis_client.get(_state_key(code))
        if not raw:
            return None
        try:
            return _deserialize_channel(json.loads(raw))
        except Exception:
            logger.exception("Failed to deserialize live channel %s -- treating as missing", code)
            return None

    async def save(self, channel: LiveChannel):
        raw = json.dumps(_serialize_channel(channel))
        await redis_client.set(_state_key(channel.code), raw, ex=CHANNEL_TTL_SECONDS)

    async def remove(self, code: str):
        code = (code or "").strip().upper()
        await redis_client.delete(_state_key(code))
        await redis_client.srem(_INDEX_KEY, code)

    async def list_public(self):
        codes = await redis_client.smembers(_INDEX_KEY)
        out = []
        for code in codes:
            channel = await self.get(code)
            if channel is None:
                # Expired (TTL) or explicitly removed but the index entry
                # didn't get cleaned up in the same call -- prune it here so
                # the index doesn't grow stale entries forever.
                await redis_client.srem(_INDEX_KEY, code)
                continue
            out.append({
                "code": channel.code,
                "name": channel.name,
                "locked": bool(channel.password),
                "quiz_id": channel.quiz_id,
                "quiz_title": channel.quiz_title,
                "participant_count": len(channel.participants),
                "state": channel.state,
                "admin_user_id": channel.admin_user_id,
            })
        return out


store = LiveChannelStore()


# --------------------------------------------------------------------------
# Cross-worker delivery. See the module docstring's "DELIVERY" section.
# --------------------------------------------------------------------------

# code -> {user_id: (connection_seq, WebSocket)}. Sockets this specific
# worker process is physically holding right now. Never shared, never
# persisted. The seq (see `next_connection_seq`) exists to break a race:
# eviction has to travel through Redis Pub/Sub (see evict_other_connections
# below), and that message can arrive *after* the very connection it was
# meant to protect has already registered -- reliably so, since a brand
# new connection's own evict-old-connections call and its own registration
# happen only a couple of awaits apart. Tagging each local registration
# with the seq the evict call was told to preserve means a same-process
# round trip through Pub/Sub can never accidentally evict the connection
# it was published for, regardless of arrival order.
_LOCAL_SOCKETS: Dict[str, Dict[int, Any]] = {}

# code -> background asyncio.Task running this worker's Redis Pub/Sub
# listener for that channel, plus a ref-count of how many local sockets are
# currently relying on it, so the listener shuts down once this worker has
# no one left in that channel instead of leaking a subscription forever.
_subscribers: Dict[str, asyncio.Task] = {}
_subscriber_refcounts: Dict[str, int] = {}


async def _deliver_local(code: str, per_user: Dict[str, dict]):
    sockets = _LOCAL_SOCKETS.get(code)
    if not sockets:
        return
    for uid_str, payload in per_user.items():
        entry = sockets.get(int(uid_str))
        if entry is None:
            continue
        _, ws = entry
        try:
            await ws.send_json(payload)
        except Exception:
            # Let that connection's own receive loop discover the
            # disconnect and clean up via its `finally` block -- see
            # app/routers/live.py's live_ws(). We don't remove it from
            # _LOCAL_SOCKETS here to avoid racing with that cleanup.
            pass


async def _deliver_evict(code: str, user_id: int, keep_seq: Optional[int]):
    sockets = _LOCAL_SOCKETS.get(code)
    if not sockets:
        return
    entry = sockets.get(user_id)
    if entry is None:
        return
    seq, ws = entry
    if keep_seq is not None and seq == keep_seq:
        # This *is* the connection the evict call was meant to protect --
        # see the _LOCAL_SOCKETS comment above for why this check exists.
        return
    # Tell the losing connection WHY it's being closed before closing it.
    # Without this, a plain ws.close() looks to that client's onclose
    # handler like an ordinary network drop, and useLiveSocket.js's
    # reconnect logic dutifully reopens a new connection -- which
    # immediately evicts *this* one's replacement in turn, and so on
    # forever (two tabs/devices for the same user ping-ponging the evict
    # every ~1s, indistinguishable in the logs from a stuck reconnect
    # loop). Sending a fatal `error` first lets the frontend's existing
    # error handling (see the 'error' case in useLiveSocket.js) mark the
    # disconnect as intentional and stop reconnecting.
    with contextlib.suppress(Exception):
        await ws.send_json({
            "type": "error",
            "message": "Connected in another tab or device",
        })
    with contextlib.suppress(Exception):
        await ws.close()
    if sockets.get(user_id) == entry:
        sockets.pop(user_id, None)


async def _subscriber_loop(code: str):
    pubsub = redis_client.pubsub()
    try:
        await pubsub.subscribe(_events_key(code))
        async for message in pubsub.listen():
            if message.get("type") != "message":
                continue
            try:
                data = json.loads(message["data"])
            except Exception:
                continue
            evict_uid = data.get("evict_user_id")
            if evict_uid is not None:
                await _deliver_evict(code, int(evict_uid), data.get("keep_seq"))
                continue
            per_user = data.get("per_user")
            if per_user:
                await _deliver_local(code, per_user)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Live channel %s: pub/sub subscriber loop crashed", code)
    finally:
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe(_events_key(code))
        with contextlib.suppress(Exception):
            await pubsub.close()


def _register_local_socket(code: str, user_id: int, ws, seq: int) -> None:
    _LOCAL_SOCKETS.setdefault(code, {})[user_id] = (seq, ws)
    _subscriber_refcounts[code] = _subscriber_refcounts.get(code, 0) + 1
    if code not in _subscribers or _subscribers[code].done():
        _subscribers[code] = asyncio.create_task(_subscriber_loop(code))


def _unregister_local_socket(code: str, user_id: int, ws) -> None:
    bucket = _LOCAL_SOCKETS.get(code)
    if bucket is not None and bucket.get(user_id, (None, None))[1] is ws:
        bucket.pop(user_id, None)
        if not bucket:
            _LOCAL_SOCKETS.pop(code, None)
    remaining = _subscriber_refcounts.get(code, 1) - 1
    if remaining <= 0:
        _subscriber_refcounts.pop(code, None)
        task = _subscribers.pop(code, None)
        if task is not None:
            task.cancel()
    else:
        _subscriber_refcounts[code] = remaining


async def next_connection_seq(code: str, user_id: int) -> int:
    """A fresh, monotonically increasing number for one user's connection
    to one channel, used solely so evict_other_connections() below can tell
    a genuinely stale connection apart from the brand new one it must never
    touch -- see the _LOCAL_SOCKETS comment for why that distinction can't
    just be "whichever socket is currently registered"."""
    return await redis_client.incr(f"live:{code}:connseq:{user_id}")


async def evict_other_connections(code: str, user_id: int, keep_seq: int):
    """Best-effort: close out any *other* socket already registered for
    this user+channel (on this worker or another), so a reload/duplicate
    tab always wins over whatever connection it's replacing. `keep_seq`
    (from next_connection_seq(), tagged onto the new connection's own
    _register_local_socket call) is what makes this safe to call in either
    order relative to registering the new connection -- without it, this
    message routinely arrives back at this exact process *after* the new
    connection has registered (it has to complete a Redis Pub/Sub round
    trip first) and would otherwise evict the very connection it was
    published to protect."""
    await _deliver_evict(code, user_id, keep_seq)
    with contextlib.suppress(Exception):
        await redis_client.publish(
            _events_key(code), json.dumps({"evict_user_id": user_id, "keep_seq": keep_seq})
        )


async def _publish(code: str, per_user: Dict[int, dict]):
    if not per_user:
        return
    payload = json.dumps({"per_user": {str(k): v for k, v in per_user.items()}})
    await redis_client.publish(_events_key(code), payload)


async def broadcast(channel: LiveChannel, message: dict, exclude_user_id: Optional[int] = None):
    per_user = {uid: message for uid in channel.participants if uid != exclude_user_id}
    await _publish(channel.code, per_user)


async def send_to_user(channel: LiveChannel, user_id: int, message: dict):
    if user_id in channel.participants:
        await _publish(channel.code, {user_id: message})


async def send_user_list(channel: LiveChannel):
    await broadcast(channel, {"type": "user_list", "users": channel.user_list()})


async def send_leaderboard(channel: LiveChannel):
    """Per-recipient leaderboard push — the host always gets it; other
    participants only get real scores when channel.show_leaderboard is on
    (otherwise they get an empty list, see LiveChannel.leaderboard_for)."""
    per_user = {
        uid: {"type": "leaderboard", "scores": channel.leaderboard_for(p)}
        for uid, p in channel.participants.items()
    }
    await _publish(channel.code, per_user)


def explain_payload(channel: LiveChannel) -> Optional[dict]:
    index = channel.explain_index
    if index < 0 or index >= len(channel.questions):
        return None
    q = channel.questions[index]
    return {
        "type": "explain_question",
        "index": index,
        "total": len(channel.questions),
        "id": q.id,
        "text": q.text,
        "question_type": q.question_type,
        "options": q.options,
        "image_url": q.image_url,
        "option_images": q.option_images,
        "correct_option": q.correct_option,
        "correct_options": q.correct_options,
        "matching_data": q.matching_data,
        "expected_answers": q.expected_answers,
        "explanation": q.explanation,
        "counts": channel.question_counts(index),
        "times": channel.question_answer_times(index),
        "avg_time": channel.average_answer_time(index),
        "answers": {
            p.username: channel.participant_answers.get(uid, {}).get(index)
            for uid, p in channel.participants.items()
            if not p.is_admin and index in channel.participant_answers.get(uid, {})
        },
    }


async def send_explain_question(channel: LiveChannel):
    payload = explain_payload(channel)
    if payload is not None:
        await broadcast(channel, payload)


async def _run_question_timer(code: str, question_index: int, time_limit: int, on_timeout):
    await asyncio.sleep(time_limit)
    # Re-read from Redis rather than trusting a stale in-memory reference --
    # some other worker (or a later call in this same process) may have
    # already moved the round on in the meantime.
    channel = await store.get(code)
    if channel is not None and channel.state == "in_progress" and channel.current_question_index == question_index:
        await on_timeout()


async def persist_live_attempts(
    channel: LiveChannel,
    only_user_ids: Optional[set] = None,
    auto_submitted: bool = False,
) -> List[str]:
    """Record each (non-host) participant's live round as a normal
    QuizAttempt -- exactly like the self-paced TakeQuiz flow -- so it shows
    up in /user/results and the admin Results page instead of vanishing the
    moment this channel's Redis entry expires.

    Only covers participants still connected/present at the moment the
    round ends. Each participant is committed independently so one bad row
    can't take down everyone else's save in the same round.
    """
    if not channel.questions:
        return []
    total_questions = len(channel.questions)
    max_points = sum(float(q.points or 0) for q in channel.questions)
    question_ids = [q.id for q in channel.questions]
    finished_at = now_ist()
    started_at = channel.started_at or finished_at
    failed_usernames: List[str] = []

    try:
        async with AsyncSessionLocal() as db:
            quiz = (await db.execute(select(Quiz).where(Quiz.id == channel.quiz_id))).scalar_one_or_none()
            if quiz is None:
                logger.error(
                    "Live channel %s: quiz_id %s no longer exists, cannot persist any attempts",
                    channel.code, channel.quiz_id,
                )
                return [p.username for uid, p in channel.participants.items() if not p.is_admin]
            passing_percentage = quiz.passing_percentage
            from app.services import question_bank as _qb
            db_questions = await _qb.list_quiz_questions(db, channel.quiz_id)

            for uid, p in channel.participants.items():
                if p.is_admin:
                    continue
                if only_user_ids is not None and uid not in only_user_ids:
                    continue
                try:
                    # Already saved (e.g. removed earlier for violations)? Don't duplicate.
                    already = (await db.execute(
                        select(QuizAttempt.id).where(
                            QuizAttempt.user_id == uid,
                            QuizAttempt.quiz_id == channel.quiz_id,
                            QuizAttempt.started_at == started_at,
                        )
                    )).scalar()
                    if already:
                        continue
                    answered_idx = channel.participant_answers.get(uid, {})
                    answers_by_qid = {
                        str(channel.questions[idx].id): opt
                        for idx, opt in answered_idx.items()
                        if 0 <= idx < total_questions
                    }
                    times_by_qid = {
                        str(channel.questions[idx].id): secs
                        for idx, secs in channel.answer_times.get(uid, {}).items()
                        if 0 <= idx < total_questions
                    }
                    correct = channel.correct_counts.get(uid, p.correct_count)
                    obtained = channel.scores.get(uid, p.score)
                    unanswered = max(0, total_questions - len(answered_idx))
                    incorrect = max(0, len(answered_idx) - correct)
                    percentage = round((obtained / max_points * 100) if max_points else 0, 2)

                    prior = (await db.execute(
                        select(func.count(QuizAttempt.id)).where(
                            QuizAttempt.user_id == uid,
                            QuizAttempt.quiz_id == channel.quiz_id,
                            QuizAttempt.submitted.is_(True),
                        )
                    )).scalar() or 0

                    attempt = QuizAttempt(
                        user_id=uid,
                        quiz_id=channel.quiz_id,
                        answers=answers_by_qid,
                        score=correct,
                        total=total_questions,
                        submitted=True,
                        started_at=started_at,
                        submitted_at=finished_at,
                        status="submitted",
                        max_points=max_points,
                        obtained_points=obtained,
                        percentage=percentage,
                        total_points=max_points,
                        time_spent_seconds=max(0, int((finished_at - started_at).total_seconds())),
                        attempt_number=prior + 1,
                        passed=percentage >= passing_percentage,
                        auto_submitted=auto_submitted,
                        correct_answers=correct,
                        incorrect_answers=incorrect,
                        partial_answers=0,
                        unanswered_questions=unanswered,
                        question_order=question_ids,
                        bookmarks=[],
                        question_times=times_by_qid,
                    )
                    db.add(attempt)
                    await db.flush()
                    # Real marks, not live-leaderboard points (which carry speed bonuses and can
                    # exceed 100%): score the saved answers exactly like a scheduled quiz.
                    from app.services.auto_grading import recompute_attempt
                    recompute_attempt(attempt, quiz, db_questions)
                    written_ids = {str(q.id) for q in db_questions if q.question_type in ("essay", "coding")}
                    if any(qid in answers_by_qid for qid in written_ids):
                        from app.services.auto_grading import auto_ai_grade_attempt
                        asyncio.get_running_loop().call_later(
                            5, lambda aid=attempt.id: asyncio.ensure_future(auto_ai_grade_attempt(aid))
                        )
                    else:
                        attempt.status = "submitted"   # fully auto-marked, same label as a scheduled quiz
                    from app.models.quiz import AttemptActivity
                    user_events = channel.violations.get(uid, [])
                    ws_events = [e for e in user_events if e.get("kind") != "evidence"]
                    frames = [e for e in user_events if e.get("kind") == "evidence"]
                    # auto_submitted is already logged in AttemptActivity below; skip it
                    # from proctoring risk scoring/events so unknown keys cannot raise KeyError.
                    proctor_events = [e for e in ws_events if e.get("type") not in ("", "auto_submitted")]
                    if channel.proctoring and (proctor_events or frames):
                        from app.models.proctoring import ProctoringSession, ProctoringEvent
                        from app.models.face import Evidence
                        from app.services.risk_score import weight_for, severity_for, risk_level
                        def _safe_weight(t):
                            try:
                                return weight_for(t)
                            except KeyError:
                                return 0.0
                        def _safe_severity(t):
                            try:
                                return severity_for(t)
                            except KeyError:
                                return "low"
                        score = 0.0
                        for ev in proctor_events:
                            score += _safe_weight(ev.get("type", ""))
                        session = ProctoringSession(
                            attempt_id=attempt.id, user_id=uid, consented=True, status="completed",
                            current_risk_score=score, risk_level=risk_level(score), ended_at=now_ist(),
                        )
                        db.add(session)
                        await db.flush()
                        unused = list(frames)
                        for ev in proctor_events:
                            etype = ev.get("type", "")
                            event = ProctoringEvent(
                                session_id=session.id, event_type=etype, confidence=1.0,
                                severity=_safe_severity(etype), confirmed=True, occurrence_count=1,
                                metadata_json={"count": ev.get("count"), "source": "live_quiz"},
                            )
                            db.add(event)
                            await db.flush()
                            match = next((f for f in unused if f.get("type") == etype), None)
                            if match:
                                unused.remove(match)
                                from datetime import datetime as _dt, timedelta as _td
                                from app.models.quiz import now_ist as _now_ist
                                _at = match.get("at")
                                _cap = (_dt.utcfromtimestamp(_at) + _td(hours=5, minutes=30)) if _at else _now_ist()
                                db.add(Evidence(session_id=session.id, event_id=event.id, evidence_type="frame",
                                                file_path=match["evidence"], captured_at=_cap,
                                                metadata_json={"event_type": etype, "source": "live_quiz"}))
                        for f in unused:  # flagged frames with no matching event still count as evidence
                            from datetime import datetime as _dt, timedelta as _td
                            from app.models.quiz import now_ist as _now_ist
                            _at = f.get("at")
                            _cap = (_dt.utcfromtimestamp(_at) + _td(hours=5, minutes=30)) if _at else _now_ist()
                            db.add(Evidence(session_id=session.id, event_id=None, evidence_type="frame",
                                            file_path=f["evidence"], captured_at=_cap,
                                            metadata_json={"event_type": f.get("type"), "source": "live_quiz"}))
                    for ev in ws_events:
                        db.add(AttemptActivity(
                            attempt_id=attempt.id,
                            event_type=ev.get("type", "unknown"),
                            metadata_json={"count": ev.get("count"), "source": "live_quiz"},
                        ))
                    if auto_submitted:
                        db.add(AttemptActivity(
                            attempt_id=attempt.id,
                            event_type="auto_submitted",
                            metadata_json={"reason": "maximum proctoring violations", "source": "live_quiz"},
                        ))
                    await db.commit()
                except Exception:
                    await db.rollback()
                    logger.exception(
                        "Failed to persist live QuizAttempt for user_id=%s (%s) in channel %s (quiz_id=%s)",
                        uid, p.username, channel.code, channel.quiz_id,
                    )
                    failed_usernames.append(p.username)
    except Exception:
        logger.exception("Failed to persist QuizAttempt rows for live channel %s", channel.code)
        failed_usernames = [p.username for uid, p in channel.participants.items() if not p.is_admin]

    return failed_usernames


async def advance_question(code: str):
    """Move a channel on to its next question (or finish it), and broadcast
    the result. Always re-loads the channel from Redis under the lock,
    since -- unlike the old in-process version -- there's no guarantee the
    caller's last-seen copy is still current."""
    finished_channel: Optional[LiveChannel] = None
    question_channel: Optional[LiveChannel] = None

    async with channel_lock(code):
        channel = await store.get(code)
        if channel is None:
            return
        channel.current_question_index += 1
        for p in channel.participants.values():
            p.answered_current = False

        if channel.current_question_index >= len(channel.questions):
            channel.state = "finished"
            channel.phase = "idle"
            await store.save(channel)
            finished_channel = channel
        else:
            index = channel.current_question_index
            q = channel.questions[index]
            channel.current_question_started_at = time.time()
            channel.phase = "question"
            channel.last_correct_index = None
            # Vote-count bars only make sense for choice-based types (MC/TF/
            # multi_select) -- matching/short_answer/essay questions have no
            # `options` list at all, so this is just an empty (harmless)
            # list for those.
            channel.answer_counts[index] = [0] * len(q.options)
            await store.save(channel)
            question_channel = channel

    if finished_channel is not None:
        failed_usernames = await persist_live_attempts(finished_channel)
        per_user = {
            uid: {"type": "quiz_ended", "final_leaderboard": finished_channel.leaderboard_for(p)}
            for uid, p in finished_channel.participants.items()
        }
        await _publish(code, per_user)
        if failed_usernames:
            admin = finished_channel.admin_participant()
            if admin is not None:
                await send_to_user(finished_channel, admin.user_id, {
                    "type": "persist_warning",
                    "message": (
                        f"Results were NOT saved to the database for: {', '.join(failed_usernames)}. "
                        "Check the server logs for details."
                    ),
                })
        return

    index = question_channel.current_question_index
    q = question_channel.questions[index]
    await broadcast(question_channel, live_question_payload(q, index, len(question_channel.questions), q.time_limit))

    async def on_timeout():
        async with channel_lock(code):
            fresh = await store.get(code)
            if fresh is None or fresh.state != "in_progress" or fresh.current_question_index != index:
                return
            fresh.phase = "results"
            fresh.last_correct_index = q.correct_option
            counts = fresh.question_counts(index)
            await store.save(fresh)
            snapshot = fresh
            snapshot_counts = counts

        # Participants only learn the round has locked — the correct answer
        # and vote breakdown are revealed later, during the admin-led
        # explanation walkthrough after the quiz finishes.
        await broadcast(
            snapshot,
            {"type": "question_locked", "index": index},
            exclude_user_id=snapshot.admin_user_id,
        )
        admin = snapshot.admin_participant()
        if admin is not None:
            await send_to_user(snapshot, admin.user_id, {
                "type": "question_ended",
                "index": index,
                "correct_index": q.correct_option,
                "counts": snapshot_counts,
                "times": snapshot.question_answer_times(index),
                "avg_time": snapshot.average_answer_time(index),
            })

        await send_leaderboard(snapshot)
        # Show the leaderboard for 5s before the next question starts —
        # also gives late joiners a window where they'll see "results" phase.
        await asyncio.sleep(5)
        await advance_question(code)

    asyncio.create_task(_run_question_timer(code, index, q.time_limit, on_timeout))
