"""Resolves the effective proctoring configuration for a quiz from its
Quiz.security_settings JSON blob.

Three modes, stored as security_settings = {"proctoring_mode": "...", "proctoring": {...}}:

- "easy": minimal-friction preset — no camera, no fullscreen requirement,
  tab switches are only logged (no forced auto-submit), no multi-monitor /
  multi-face / object detection. High risk-score tolerance.
- "strict": maximum-integrity preset — camera + fullscreen required, low
  tab-switch tolerance, multi-monitor / multi-face / object detection all
  on, tight warn/auto-submit thresholds.
- "manual": every setting below is admin-controlled independently — see
  DEFAULTS for the shape/fallback of an incomplete manual config. Any key
  the admin didn't set falls back to DEFAULTS, never to the easy/strict
  preset, so a half-filled manual config behaves predictably.

Read by both the frontend (via QuizOut.proctoring / the Quiz.proctoring
model property, so the UI never has to duplicate this resolution logic)
and the backend itself (per-quiz risk-score thresholds, which camera/
browser signals are even scored — see risk_score.py / proctoring_ingest.py).
"""
from typing import Any, Dict, Optional

DEFAULTS: Dict[str, Any] = {
    "camera": False,
    "fullscreen": False,
    "tab_switch_detect": True,
    # 0 = unlimited / warn-only — never auto-submits on tab-switch count
    # alone. >0 auto-submits the moment that many switches are recorded.
    "tab_switch_limit": 0,
    "multi_monitor": False,
    "multi_face": False,
    "object_detection": False,
    # Compares live camera frames against the candidate's enrolled ID
    # photo (see app/services/face_service.py). Only meaningful when
    # `camera` is also on.
    "face_identity": False,
    # Matches risk_score.risk_level()'s "medium"/"high" boundaries by
    # default — a session's decaying, weighted risk score crossing
    # warn_threshold surfaces a one-time warning to the student;
    # crossing auto_submit_threshold auto-submits the attempt.
    "warn_threshold": 40,
    "auto_submit_threshold": 70,
}

PRESETS: Dict[str, Dict[str, Any]] = {
    "easy": {
        **DEFAULTS,
        "camera": False,
        "fullscreen": False,
        "tab_switch_detect": True,
        "tab_switch_limit": 0,
        "multi_monitor": False,
        "multi_face": False,
        "object_detection": False,
        "face_identity": False,
        "warn_threshold": 60,
        "auto_submit_threshold": 90,
    },
    "strict": {
        **DEFAULTS,
        "camera": True,
        "fullscreen": True,
        "tab_switch_detect": True,
        "tab_switch_limit": 2,
        "multi_monitor": True,
        "multi_face": True,
        "object_detection": True,
        "face_identity": True,
        "warn_threshold": 30,
        "auto_submit_threshold": 60,
    },
}

VALID_MODES = {"easy", "strict", "manual"}


def resolve_proctoring_config(security_settings: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Always returns a fully-populated config dict (every DEFAULTS key
    present, plus "mode") regardless of how sparse/missing/malformed
    security_settings is — callers never need their own fallback logic.
    """
    settings = security_settings or {}
    mode = settings.get("proctoring_mode", "easy")
    if mode not in VALID_MODES:
        mode = "easy"

    if mode == "manual":
        manual = settings.get("proctoring") or {}
        if not isinstance(manual, dict):
            manual = {}
        resolved = {**DEFAULTS, **{k: v for k, v in manual.items() if k in DEFAULTS}}
    else:
        resolved = dict(PRESETS[mode])

    resolved["mode"] = mode
    return resolved
