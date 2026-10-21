"""
Create sample users.

Usage:
    python seed_user.py
"""

import asyncio

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.user import User
from app.core.security import hash_password


SAMPLE_USERS = [
    {
        "name": "Admin",
        "username": "admin2",
        "email": "user4@gmail.com",
        "password": "Admin@123",
        "is_admin": True,
        "profile_url": None,
    },
]


async def seed_users():
    async with AsyncSessionLocal() as db:
        try:
            for user_data in SAMPLE_USERS:

                # Check username OR email
                result = await db.execute(
                    select(User).where(
                        (User.username == user_data["username"])
                        | (User.email == user_data["email"])
                    )
                )

                existing_user = result.scalars().first()

                if existing_user:
                    print(
                        f"⚠️ User already exists: "
                        f"{existing_user.username} ({existing_user.email})"
                    )
                    continue

                # Create user
                user = User(
                    name=user_data["name"],
                    username=user_data["username"],
                    email=user_data["email"],
                    hashed_password=hash_password(user_data["password"]),
                    is_admin=user_data["is_admin"],
                    profile_url=user_data["profile_url"],
                )

                db.add(user)

                print(f"➕ Added user: {user_data['username']}")

            await db.commit()

            print("✅ User seed completed!")

        except Exception as exc:
            await db.rollback()
            print(f"❌ User seed failed: {exc}")
            raise
import asyncio
import selectors

if __name__ == "__main__":
    asyncio.run(
        seed_users(),
        loop_factory=lambda: asyncio.SelectorEventLoop(
            selectors.SelectSelector()
        ),
    )