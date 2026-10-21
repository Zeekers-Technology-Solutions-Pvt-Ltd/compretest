"""Validation and authoritative state calculation for quiz lifecycle."""
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

VALID_SCORING_MODES = {"fixed", "negative", "time_bonus", "time_penalty"}
VALID_JOIN_POLICIES = {"open", "approval", "invite_only"}
VALID_AUDIENCES = {"all", "group", "public_catalog"}


def validate_quiz_configuration(data) -> None:
    start = getattr(data, "scheduled_start", None)
    end = getattr(data, "scheduled_end", None)
    if start and end and start >= end:
        raise HTTPException(400, "Scheduled end must be after scheduled start")
    if getattr(data, "audience", None) is not None and data.audience not in VALID_AUDIENCES:
        raise HTTPException(400, "audience must be 'all', 'group', or 'public_catalog'")
    if getattr(data, "duration_minutes", None) is not None and data.duration_minutes <= 0:
        raise HTTPException(400, "Quiz time limit must be greater than zero")
    if getattr(data, "max_attempts", None) is not None and data.max_attempts < 1:
        raise HTTPException(400, "Maximum attempts must be at least one")
    if getattr(data, "scoring_mode", None) is not None and data.scoring_mode not in VALID_SCORING_MODES:
        raise HTTPException(400, "Invalid scoring mode")
    if getattr(data, "join_policy", None) is not None and data.join_policy not in VALID_JOIN_POLICIES:
        raise HTTPException(400, "Invalid live join policy")
    for name in ("time_bonus", "time_penalty"):
        value = getattr(data, name, None)
        if value is not None and value < 0:
            raise HTTPException(400, f"{name.replace('_', ' ').capitalize()} cannot be negative")
    timezone = getattr(data, "timezone", None)
    if timezone:
        try:
            ZoneInfo(timezone)
        except Exception as exc:
            raise HTTPException(400, "Timezone must be a valid IANA timezone") from exc


def effective_quiz_status(quiz, now: datetime) -> str:
    """Derive time-based state without trusting a browser clock."""
    if quiz.status in {"archived", "ended"}:
        return quiz.status
    if quiz.status == "draft":
        return "draft"
    if quiz.quiz_type == "live" and quiz.status == "live":
        return "live"
    if quiz.scheduled_end and now > quiz.scheduled_end:
        return "ended"
    if quiz.scheduled_start and now < quiz.scheduled_start:
        return "scheduled"
    return "ready"
