"""
Create the first Super Admin account.

There is deliberately no public "become a super admin" endpoint -- same
rationale as app/seed/organization_seed.py for Organizations. Run this
once per environment to bootstrap the account that can then manage every
Organization (POST/PUT /superadmin/organizations/*), every self-registered
student (/superadmin/students/*), and the public exam catalog (/admin/exams/*
-- see app/routers/admin.py, now gated on get_super_admin_user).

is_admin=True is set here for the same reason it's set on an org Admin/
Manager: it's the existing "can reach /admin routes" flag used throughout
app/routers/admin.py (question/quiz CRUD etc.), which a Super Admin also
needs in order to create/edit exam-tagged Quiz and Question rows through
those same routes (owner_id = this account, organization_id left NULL).
`role` is what actually distinguishes a Super Admin from an org Admin --
see UserRole in app/models/user.py and get_super_admin_user in
app/core/security.py.

Usage:
    python -m app.seed.superadmin_seed
"""

import asyncio
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.user import User, UserRole
from app.core.security import hash_password


# Edit before running, or override via environment/CLI if you prefer --
# kept as a simple inline constant to match this project's other seed
# scripts (organization_seed.py, single_user.py).
SUPER_ADMIN = {
    "name": "Platform Super Admin",
    "username": "superadmin",
    "email": "superadmin@example.com",
    "password": "Admin@123",
}


async def seed_super_admin():
    async with AsyncSessionLocal() as db:
        try:
            result = await db.execute(
                select(User).where(
                    (User.username == SUPER_ADMIN["username"]) | (User.email == SUPER_ADMIN["email"])
                )
            )
            user = result.scalar_one_or_none()

            if user:
                # Already exists (e.g. re-running this script) -- just
                # promote it rather than creating a duplicate. Never
                # overwrites an existing password.
                user.is_admin = True
                user.role = UserRole.SUPER_ADMIN
                user.organization_id = None
                print(f"🔗 Promoted existing user to super admin: {user.username}")
            else:
                user = User(
                    name=SUPER_ADMIN["name"],
                    username=SUPER_ADMIN["username"],
                    email=SUPER_ADMIN["email"],
                    hashed_password=hash_password(SUPER_ADMIN["password"]),
                    is_admin=True,
                    role=UserRole.SUPER_ADMIN,
                )
                db.add(user)
                print(f"➕ Created super admin: {user.username} / {SUPER_ADMIN['password']}")
                print("   ⚠️  Change this password after first login.")

            await db.commit()
            print("✅ Super admin seed completed!")

        except Exception as exc:
            await db.rollback()
            print(f"❌ Super admin seed failed: {exc}")
            raise


if __name__ == "__main__":
    asyncio.run(
        seed_super_admin(),
        loop_factory=lambda: asyncio.SelectorEventLoop(
            selectors.SelectSelector()
        ),
    )
