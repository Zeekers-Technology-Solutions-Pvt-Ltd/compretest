"""
Shared async Redis client.

Why this exists: app/live_session_manager.py's LiveChannelStore used to be a
plain in-process dict. That's fine with a single uvicorn process, but this
app runs behind gunicorn with multiple worker processes (see the dockerfile),
each with its own separate Python memory. A channel created on worker A was
invisible to a request that happened to land on worker B -- "Channel not
found" for students joining, the admin's channel list flickering between
requests depending on which worker answered it, and the admin/student
sockets each only seeing their own worker's copy of who's connected.

Redis gives every worker a single shared place to read/write channel state,
plus Pub/Sub to deliver a message to a participant's socket regardless of
which worker process is actually holding that TCP connection. See the
module docstring in app/live_session_manager.py for how the pieces fit
together.
"""
import os
import uuid

from redis.asyncio import Redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# decode_responses=True so everything read back is str, not bytes -- every
# value we store here is JSON text.
redis_client: Redis = Redis.from_url(REDIS_URL, decode_responses=True)

# One id per worker process. Used to (a) tag which worker currently
# "owns" a live channel's question timer (see live_session_manager.py's
# _try_acquire_timer_lock), and (b) let a worker recognise + ignore its
# own pub/sub broadcasts, since it already delivered the message to its
# local sockets directly instead of round-tripping through Redis.
WORKER_ID = uuid.uuid4().hex

# Pub/Sub channel name for one live-quiz code. Every worker holding at
# least one participant socket for `code` subscribes to this channel;
# publishing here fans a message out to *all* of them regardless of which
# process actually holds the recipient's TCP connection -- see
# live_session_manager.broadcast().
def ws_pubsub_channel(code: str) -> str:
    return f"live:pubsub:{code.upper()}"


# Redis key holding one live channel's JSON-serialized shared state (see
# LiveChannel.to_redis/from_redis in live_session_manager.py).
def channel_state_key(code: str) -> str:
    return f"live:channel:{code.upper()}"


# Redis key for the lock that decides which single worker's asyncio task
# runs a given channel's question timer / advance_question loop. Without
# this, every worker holding any participant of a channel would each spawn
# their own copy of the timer and every one of them would fire advance_question.
def timer_lock_key(code: str) -> str:
    return f"live:timerlock:{code.upper()}"


# Set membership of every active channel code, so list_public() doesn't
# need a Redis KEYS scan (unsafe/slow on a shared production instance).
CHANNELS_INDEX_KEY = "live:channels:index"
