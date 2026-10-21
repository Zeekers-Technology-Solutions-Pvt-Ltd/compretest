"""Resolves the effective device-availability restriction for a quiz from
its Quiz.security_settings JSON blob -- the sibling of
app/services/proctoring_config.py, following the same "always return a
fully-populated dict" contract.

Stored as security_settings = {..., "allowed_devices": {"desktop": bool,
"tablet": bool, "mobile": bool}}. Any key the admin didn't set falls back
to DEVICE_DEFAULTS (everything allowed), so an existing quiz with no
allowed_devices key at all -- every quiz created before this feature --
keeps working on every device, unchanged.

Read by the frontend (via QuizOut.device_restriction / the
Quiz.device_restriction model property) to gate the "Ready to start?"
screen client-side -- see QuizPermissions.jsx / TakeQuiz.jsx /
PublicTakeQuiz.jsx / LiveQuiz.jsx. Currently client-enforced only (same
trust level as the rest of the pre-start checks there); there's no
device-fingerprint signal recorded on the attempt yet to re-check this
server-side.
"""
from typing import Any, Dict, Optional

DEVICE_DEFAULTS: Dict[str, bool] = {
    "desktop": True,
    "tablet": True,
    "mobile": True,
}


def resolve_device_restriction(security_settings: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    """Always returns a dict with exactly the three DEVICE_DEFAULTS keys,
    coerced to bool, regardless of how sparse/missing/malformed
    security_settings is."""
    settings = security_settings or {}
    raw = settings.get("allowed_devices")
    if not isinstance(raw, dict):
        raw = {}
    return {key: bool(raw.get(key, default)) for key, default in DEVICE_DEFAULTS.items()}
