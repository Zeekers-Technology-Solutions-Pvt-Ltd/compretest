from sqlalchemy import select

from app.models.proctoring import ProctoringSession
from app.models.quiz import now_ist
from app.services.proctoring_ingest import resolve_session_proctoring_config
from app.services.risk_score import decay_score, risk_level


async def close_active_sessions(db, attempt_id: int) -> None:
    """Close integrity sessions when their authoritative attempt ends."""
    rows = (await db.execute(select(ProctoringSession).where(
        ProctoringSession.attempt_id == attempt_id,
        ProctoringSession.status == "active",
    ))).scalars().all()
    now = now_ist()
    for item in rows:
        config = await resolve_session_proctoring_config(db, item)
        item.current_risk_score = round(decay_score(item.current_risk_score or 0, item.last_score_at, now), 2)
        item.risk_level = risk_level(item.current_risk_score, config)
        item.status = "ended"
        item.ended_at = now
