"""
Container start-up bootstrap (run by docker-entrypoint.sh BEFORE gunicorn).

1. Fails fast on an unsafe production configuration.
2. Waits until PostgreSQL accepts connections.
3. Brings the schema up to date:
     - if the Alembic folder is present  -> `alembic upgrade head`
     - otherwise (fresh checkout, alembic/ is gitignored) -> create any
       missing tables straight from the SQLAlchemy models (idempotent).
4. Optionally creates the super admin (SEED_SUPERADMIN=true). The seed never
   overwrites an existing user's password, so it is safe on every restart.

Runs once per container start -- not once per gunicorn worker.
"""
import asyncio
import importlib
import os
import pkgutil
import subprocess
import sys
import time

from sqlalchemy import text

DEFAULT_SECRET = "supersecretkey_change_in_production"


def _truthy(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def check_production_config() -> None:
    if os.getenv("APP_ENV", "").strip().lower() != "production":
        return
    problems = []
    secret = os.getenv("SECRET_KEY", DEFAULT_SECRET)
    if secret == DEFAULT_SECRET or len(secret) < 32:
        problems.append("SECRET_KEY must be set to a random value of 32+ characters "
                        "(openssl rand -hex 32).")
    if os.getenv("ALLOWED_ORIGINS", "*").strip() in {"", "*"}:
        problems.append("ALLOWED_ORIGINS must list your real site origin(s), not '*'.")
    if not os.getenv("DATABASE_URL"):
        problems.append("DATABASE_URL is not set.")
    if problems:
        print("\n❌ Unsafe production configuration:")
        for p in problems:
            print(f"   - {p}")
        sys.exit(1)


async def wait_for_db(timeout: int = 60) -> None:
    from app.database import engine

    deadline = time.time() + timeout
    last_error = None
    while time.time() < deadline:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            print("✅ Database reachable")
            return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            print("… waiting for database")
            await asyncio.sleep(2)
    print(f"❌ Database not reachable after {timeout}s: {last_error}")
    sys.exit(1)


async def create_missing_tables() -> None:
    from app.database import Base, engine

    importlib.import_module("app.models")
    for mod in pkgutil.iter_modules(importlib.import_module("app.models").__path__):
        importlib.import_module(f"app.models.{mod.name}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("✅ Schema ensured from models (create_all)")


async def ensure_enum_values() -> None:
    """create_all never alters an existing Postgres enum, so values added to a
    Python enum later (exam categories) are appended here. Idempotent."""
    from sqlalchemy import text
    from app.database import engine
    from app.models.exam import ExamCategoryEnum

    try:
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            for member in ExamCategoryEnum:
                await conn.execute(text(f"ALTER TYPE examcategoryenum ADD VALUE IF NOT EXISTS '{member.name}'"))
        print("✅ Exam category enum up to date")
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️  Could not update exam category enum: {exc}")


def migrate() -> None:
    if os.path.isfile("alembic.ini") and os.path.isdir("alembic"):
        print("▶ alembic upgrade head")
        subprocess.run(["alembic", "upgrade", "head"], check=True)
    else:
        print("ℹ️  No alembic/ folder in this image -- creating tables from models.")
        asyncio.run(create_missing_tables())
    asyncio.run(ensure_enum_values())


def seed() -> None:
    if _truthy("SEED_SUPERADMIN"):
        print("▶ seeding super admin")
        subprocess.run([sys.executable, "-m", "app.seed.superadmin_seed"], check=True)


def main() -> None:
    check_production_config()
    asyncio.run(wait_for_db())
    migrate()
    seed()


if __name__ == "__main__":
    main()
