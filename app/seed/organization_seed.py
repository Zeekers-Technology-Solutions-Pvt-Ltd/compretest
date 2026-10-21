"""
Create Organizations (+ their org admin accounts).

Organizations are deliberately never created through a public API endpoint
(see app/routers/organization.py) -- a seed script or a direct DB insert is
the intended way to bring a new tenant onto the platform, same as this
project's existing app/seed/user_seed.py / single_user.py for one-off user
seeding.

For each entry in ORGANIZATIONS below, this:
  1. Creates the Organization if one with that slug doesn't already exist
     (idempotent -- safe to re-run).
  2. Creates (or, if the username/email already exists, just re-links) one
     org-admin User for it: is_admin=True, role='admin', organization_id
     pointed at the new org -- see UserRole.ADMIN in app/models/user.py.
     That admin can then sign in and use POST /admin/managers (see
     app/routers/organization.py) to bring Managers into the org from the
     UI instead of editing this file further.

Usage:
    python -m app.seed.organization_seed
"""

import asyncio
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.organization import Organization
from app.models.user import User, UserRole
from app.core.security import hash_password


# Edit this list to seed one or more organizations. `admin` is the first
# org-admin account for that organization -- more managers/admins can be
# added afterwards from the Organization page in the UI.
ORGANIZATIONS = [
    {
        "name": "Thiagarajar College of Engineering - (TCE)",
        "slug": "tce",
        "description": "PLACEMENTS & INTERNSHIPS · Highest package: ₹28 LPA and average package: ₹7.25 LPA during the academic year 2024–25",
        "admin": {
            "name": "tceadmin",
            "username": "tceadmin",
            "email": "tce@gmail.com",
            "password": "Admin@123",
        },
    },
]


async def _get_or_create_organization(db, org_data: dict) -> Organization:
    result = await db.execute(select(Organization).where(Organization.slug == org_data["slug"]))
    org = result.scalar_one_or_none()
    if org:
        print(f"⚠️  Organization already exists: {org.name} (slug={org.slug})")
        return org

    org = Organization(
        name=org_data["name"],
        slug=org_data["slug"],
        description=org_data.get("description"),
    )
    db.add(org)
    await db.flush()  # assign org.id for the admin user below
    print(f"🏢 Created organization: {org.name} (slug={org.slug})")
    return org


async def _get_or_create_org_admin(db, org: Organization, admin_data: dict) -> User:
    result = await db.execute(
        select(User).where(
            (User.username == admin_data["username"]) | (User.email == admin_data["email"])
        )
    )
    user = result.scalar_one_or_none()

    if user:
        # Already exists (e.g. re-running this script, or an account
        # created another way) -- link it to this org as an admin instead
        # of creating a duplicate. Never overwrites an existing password.
        user.is_admin = True
        user.role = UserRole.ADMIN
        user.organization_id = org.id
        print(f"🔗 Linked existing user as org admin: {user.username} -> {org.name}")
        return user

    user = User(
        name=admin_data["name"],
        username=admin_data["username"],
        email=admin_data["email"],
        hashed_password=hash_password(admin_data["password"]),
        is_admin=True,
        role=UserRole.ADMIN,
        organization_id=org.id,
    )
    db.add(user)
    print(f"➕ Created org admin: {user.username} / {admin_data['password']} -> {org.name}")
    return user


async def seed_organizations():
    async with AsyncSessionLocal() as db:
        try:
            for org_data in ORGANIZATIONS:
                org = await _get_or_create_organization(db, org_data)
                await _get_or_create_org_admin(db, org, org_data["admin"])

            await db.commit()
            print("✅ Organization seed completed!")

        except Exception as exc:
            await db.rollback()
            print(f"❌ Organization seed failed: {exc}")
            raise


if __name__ == "__main__":
    asyncio.run(
        seed_organizations(),
        loop_factory=lambda: asyncio.SelectorEventLoop(
            selectors.SelectSelector()
        ),
    )
