"""
Read-only check: does an admin / super-admin exist, and can the default
seeded credentials log in?

Usage (inside the backend container or any env with DATABASE_URL set):
    python -m app.seed.check_admin

Never writes to the database. Prints every admin-capable account, then
verifies the default seed password from app/seed/superadmin_seed.py against
the stored hash.
"""

import asyncio
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.user import User, UserRole
from app.core.security import verify_password
from app.seed.superadmin_seed import SUPER_ADMIN


async def main():
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(
                (User.is_admin.is_(True))
                | (User.role.in_([UserRole.SUPER_ADMIN, UserRole.ADMIN]))
            ).order_by(User.id)
        )
        admins = result.scalars().all()

        if not admins:
            print("❌ No admin users found. Run:  python -m app.seed.superadmin_seed")
            return

        print(f"Found {len(admins)} admin-capable account(s):\n")
        print(f"{'id':<5}{'username':<22}{'email':<32}{'role':<13}{'verified':<10}has_password")
        for u in admins:
            print(
                f"{u.id:<5}{u.username:<22}{u.email:<32}{str(u.role):<13}"
                f"{str(u.is_email_verified):<10}{bool(u.hashed_password)}"
            )

        print("\nDefault seed credentials (app/seed/superadmin_seed.py):")
        print(f"  username: {SUPER_ADMIN['username']}")
        print(f"  password: {SUPER_ADMIN['password']}")

        seeded = next((u for u in admins if u.username == SUPER_ADMIN["username"]), None)
        if seeded is None:
            print("\n⚠️  Default user not found (it may have been renamed or never seeded).")
        elif not seeded.hashed_password:
            print("\n⚠️  Default user has no password (Google-only account).")
        elif verify_password(SUPER_ADMIN["password"], seeded.hashed_password):
            print("\n✅ Default password is still valid -- change it after first login.")
        else:
            print("\nℹ️  Default password no longer matches (it was changed) -- use the current one.")
        if seeded is not None and not seeded.is_email_verified:
            print("⚠️  is_email_verified is false -> /auth/login returns 403 email_not_verified.")


if __name__ == "__main__":
    asyncio.run(
        main(),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )
