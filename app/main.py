import asyncio
import logging
import os
import selectors
from datetime import timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.quiz import now_ist
from app.routers import (
    auth,
    admin,
    organization,
    user,
    ws,
    live,
    public,
    proctoring,
    ai_admin,
    ai_chat,
    courses,
    assessment_types,
    exams,
    superadmin,
    paper_ingestion,
    paper_templates,
    question_import,
    student_ai,
    student_ai_written,
    group_chat,
)


# ---------------------------------------------------------
# Windows + Psycopg async compatibility
# ---------------------------------------------------------
def selector_event_loop():
    return asyncio.SelectorEventLoop(
        selectors.SelectSelector()
    )


load_dotenv()

# Without this, every logger.info()/logger.warning() call anywhere in
# the app (including app/services/exam_sources/* -- the only place we
# can currently see WHY an auto-import search came back empty) is
# silently dropped: Python's root logger defaults to level=WARNING with
# no handler attached, so nothing from our own modules ever reaches the
# console -- only uvicorn's own independently-configured access/error
# logs show up. This makes every app-level logger.info(...) call
# actually print.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

_origins_env = os.getenv("ALLOWED_ORIGINS", "*")
ALLOWED_ORIGINS = [o.strip() for o in _origins_env.split(",")]


app = FastAPI(
    title="Quiz App",
    description="MCQ Quiz platform with Admin & User panels + WebSocket live monitoring",
    version="1.0.0",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(organization.router)
app.include_router(user.router)
app.include_router(ws.router)
app.include_router(live.router)
app.include_router(public.router)
app.include_router(proctoring.router)
app.include_router(ai_admin.router)
app.include_router(ai_chat.router)
app.include_router(courses.router)
app.include_router(assessment_types.router)
app.include_router(exams.router)
app.include_router(superadmin.router)
app.include_router(paper_ingestion.router)
app.include_router(paper_templates.router)
app.include_router(paper_templates.export_router)
app.include_router(question_import.router)
app.include_router(student_ai.router)
app.include_router(student_ai_written.router)
app.include_router(group_chat.router)


_expiry_reaper_task = None
_reminder_dispatcher_task = None


# ---------------------------------------------------------
# Quiz-start reminder dispatcher ("send the link 1 hour before start")
# ---------------------------------------------------------
async def _reminder_dispatcher():
    """Every 60s, finds published quizzes whose scheduled_start falls
    within the next hour and haven't had a reminder sent for their
    current scheduled_start yet, emails the resolved recipients (same
    audience/assignment rules as the notify-on-publish email -- see
    send_quiz_start_reminders / _resolve_quiz_recipients in
    app/routers/admin.py), and marks reminder_sent_at so it never fires
    twice for the same start time. Rescheduling a quiz's scheduled_start
    (PUT /admin/quizzes/{id}) resets reminder_sent_at back to NULL,
    re-arming this for the new time.

    reminder_sent_at is set and committed BEFORE the emails are sent (not
    after), so a crash mid-send can never cause a duplicate batch on the
    next poll -- the trade-off is that a crash could in rare cases mean
    some recipients in that batch never got their email; this favours
    "never spam" over "guaranteed delivery", matching the reminder's
    best-effort, non-critical nature.
    """
    from app.models.quiz import Quiz
    from app.routers.admin import send_quiz_start_reminders

    while True:
        try:
            now = now_ist()
            window_end = now + timedelta(hours=1)

            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(Quiz).where(
                        Quiz.status == "ready",
                        Quiz.scheduled_start.is_not(None),
                        Quiz.scheduled_start > now,
                        Quiz.scheduled_start <= window_end,
                        Quiz.reminder_sent_at.is_(None),
                    )
                )
                due_quizzes = result.scalars().all()

                for quiz in due_quizzes:
                    quiz.reminder_sent_at = now_ist()
                    await db.commit()
                    try:
                        sent = await send_quiz_start_reminders(db, quiz)
                        print(f"\u23f0 sent {sent} start-reminder email(s) for quiz {quiz.id}")
                    except Exception as exc:
                        print(f"\u26a0\ufe0f reminder send failed for quiz {quiz.id}: {exc}")

        except asyncio.CancelledError:
            raise

        except Exception as exc:
            print(f"\u26a0\ufe0f reminder dispatcher failed: {exc}")

        await asyncio.sleep(60)


# ---------------------------------------------------------
# Expiry reaper
# ---------------------------------------------------------
async def _expiry_reaper():
    while True:
        try:
            from sqlalchemy.orm import selectinload
            from app.models.quiz import QuizAttempt
            from app.routers.user import finalize_if_expired

            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(QuizAttempt)
                    .options(selectinload(QuizAttempt.quiz))
                    .where(
                        QuizAttempt.submitted.is_(False)
                    )
                )

                attempts = result.scalars().all()

                for attempt in attempts:
                    if attempt.quiz is not None:
                        await finalize_if_expired(
                            db,
                            attempt,
                            attempt.quiz
                        )

        except asyncio.CancelledError:
            raise

        except Exception as exc:
            print(f"⚠️ expiry reaper failed: {exc}")

        await asyncio.sleep(15)


# ---------------------------------------------------------
# Startup
# ---------------------------------------------------------
# ---------------------------------------------------------
# Health checks (Docker / load balancer / uptime monitors)
# ---------------------------------------------------------
@app.get("/health", include_in_schema=False)
async def health():
    """Liveness: the process is up."""
    return {"status": "ok"}


@app.get("/health/ready", include_in_schema=False)
async def health_ready():
    """Readiness: database and Redis answer."""
    from fastapi.responses import JSONResponse
    from sqlalchemy import text as _text
    from app.redis_client import redis_client

    checks = {}
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(_text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {type(exc).__name__}"
    try:
        await redis_client.ping()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = f"error: {type(exc).__name__}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503)


@app.on_event("startup")
async def startup():

    print("🚀 Starting Quiz App...")

    # Schema is managed by Alembic migrations.
    # Run `alembic upgrade head` before starting the app.

    # Start expiry reaper
    global _expiry_reaper_task, _reminder_dispatcher_task

    if (
        _expiry_reaper_task is None
        or _expiry_reaper_task.done()
    ):
        _expiry_reaper_task = asyncio.create_task(
            _expiry_reaper()
        )

    if (
        _reminder_dispatcher_task is None
        or _reminder_dispatcher_task.done()
    ):
        _reminder_dispatcher_task = asyncio.create_task(
            _reminder_dispatcher()
        )

    print("✅ Quiz App startup completed")


# ---------------------------------------------------------
# Shutdown
# ---------------------------------------------------------
@app.on_event("shutdown")
async def shutdown():

    global _expiry_reaper_task, _reminder_dispatcher_task

    if (
        _expiry_reaper_task
        and not _expiry_reaper_task.done()
    ):
        _expiry_reaper_task.cancel()

        try:
            await _expiry_reaper_task

        except asyncio.CancelledError:
            pass

    if (
        _reminder_dispatcher_task
        and not _reminder_dispatcher_task.done()
    ):
        _reminder_dispatcher_task.cancel()

        try:
            await _reminder_dispatcher_task

        except asyncio.CancelledError:
            pass

    print("🛑 Quiz App shutdown completed")


# ---------------------------------------------------------
# Root
# ---------------------------------------------------------
@app.get("/")
async def root():
    return {
        "message": "Quiz App API",
        "docs": "/docs"
    }


# ---------------------------------------------------------
# Local development entry point
# ---------------------------------------------------------
if __name__ == "__main__":

    import uvicorn

    print("🔧 Starting Uvicorn with SelectorEventLoop...")

    asyncio.run(
        uvicorn.Server(
            uvicorn.Config(
                "app.main:app",
                host="0.0.0.0",
                port=8000,
                reload=False,
            )
        ).serve(),
        loop_factory=selector_event_loop,
    )