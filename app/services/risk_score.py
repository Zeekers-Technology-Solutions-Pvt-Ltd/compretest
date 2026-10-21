"""Configurable, decaying risk signals; never a finding of misconduct."""

import os
from datetime import datetime, timezone
from typing import Optional


EVENT_WEIGHTS = {
    "face_not_detected": 20,
    "multiple_faces": 50,
    "unknown_face": 40,
    "phone_detected": 40,
    "tab_switched": 15,
    "window_blurred": 10,
    "fullscreen_exited": 15,
    "copy_attempt": 8,
    "paste_attempt": 8,
    "screen_share_stopped": 15,
    "multi_monitor_detected": 30,
    "gaze_away": 10,
}


DEFAULT_WARN_THRESHOLD = 40
DEFAULT_AUTO_SUBMIT_THRESHOLD = 70


def _weight(event_type: str) -> float:
    return float(
        os.getenv(
            f"PROCTORING_WEIGHT_{event_type.upper()}",
            EVENT_WEIGHTS[event_type]
        )
    )


def weight_for(event_type: str) -> float:
    """Return risk score weight for an event type."""

    if event_type not in EVENT_WEIGHTS:
        return 0.0

    return _weight(event_type)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """
    Normalize datetime to UTC-aware datetime.

    Database timestamps may sometimes be timezone-naive,
    while application timestamps may be timezone-aware.
    """

    if dt is None:
        return None

    if dt.tzinfo is None:
        # Assume naive datetime stored in DB is UTC
        return dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(timezone.utc)


def decay_score(
    score: float,
    last_at: Optional[datetime],
    now: Optional[datetime] = None,
) -> float:
    """
    Decay risk score based on elapsed time.
    """

    if not last_at:
        return float(score or 0)

    if now is None:
        now = datetime.now(timezone.utc)

    # Normalize both datetimes to UTC-aware
    last_at = _ensure_utc(last_at)
    now = _ensure_utc(now)

    per_minute = max(
        0.0,
        float(
            os.getenv(
                "PROCTORING_SCORE_DECAY_PER_MINUTE",
                "2"
            )
        )
    )

    elapsed_minutes = max(
        0.0,
        (now - last_at).total_seconds() / 60
    )

    return max(
        0.0,
        float(score or 0) - (elapsed_minutes * per_minute)
    )


def risk_level(
    score: float,
    thresholds: Optional[dict] = None,
) -> str:

    warn_at = (
        thresholds or {}
    ).get(
        "warn_threshold",
        DEFAULT_WARN_THRESHOLD
    )

    auto_submit_at = (
        thresholds or {}
    ).get(
        "auto_submit_threshold",
        DEFAULT_AUTO_SUBMIT_THRESHOLD
    )

    if score > auto_submit_at:
        return "high"

    if score > warn_at:
        return "medium"

    if score > 20:
        return "low"

    return "normal"


def severity_for(event_type: str) -> str:
    score = _weight(event_type)

    return (
        "high"
        if score >= 15
        else "medium"
        if score >= 10
        else "low"
    )


def add_event_score(
    session,
    event_type: str,
    now: Optional[datetime] = None,
    thresholds: Optional[dict] = None,
) -> None:

    if now is None:
        now = datetime.now(timezone.utc)

    # Normalize current timestamp
    now = _ensure_utc(now)

    current_score = decay_score(
        session.current_risk_score or 0,
        session.last_score_at,
        now,
    )

    new_score = current_score + _weight(event_type)

    session.current_risk_score = round(
        min(100.0, new_score),
        2,
    )

    session.last_score_at = now

    session.risk_level = risk_level(
        session.current_risk_score,
        thresholds,
    )