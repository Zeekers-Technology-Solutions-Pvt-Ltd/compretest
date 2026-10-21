import os
import bcrypt
from datetime import datetime, timedelta
from typing import Optional
from dotenv import load_dotenv
from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models.user import User, UserRole
from app.models.organization import Organization

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY", "supersecretkey_change_in_production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 30  # 1 month

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db)
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None:
            raise credentials_exception
        user_id = int(user_id)
    except (JWTError, ValueError):
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise credentials_exception

    # Checked on every request (not just at login) so a Super Admin
    # suspending an account or an org takes effect immediately, even for
    # a token issued before the suspension -- see User.is_active /
    # Organization.status (app/models/user.py, app/models/organization.py).
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated")
    if user.organization_id is not None:
        org = await db.get(Organization, user.organization_id)
        if org is not None and org.status == "suspended":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your organization has been suspended")

    return user


async def get_admin_user(current_user: User = Depends(get_current_user)):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


async def get_super_admin_user(current_user: User = Depends(get_current_user)):
    """Platform-wide access -- role == 'super_admin' (see UserRole in
    app/models/user.py). Use this for endpoints that manage the public
    exam catalog (Exam/ExamSubject/Question/Quiz with no organization_id),
    every Organization, and self-registered (org-less) students. Deliberately
    a separate, narrower dependency from get_admin_user/get_org_admin_user --
    an org Admin must never reach a Super-Admin-gated route just because
    is_admin is also True for their role.
    """
    if current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super admin access required")
    return current_user


async def get_org_admin_user(current_user: User = Depends(get_current_user)):
    """Org-wide access only -- role == 'admin' (see UserRole in
    app/models/user.py), not a Manager. Use this for endpoints that should
    see/manage everything under an organization: org profile CRUD, manager
    management, org-wide student/quiz listings. A Manager still passes
    get_admin_user (is_admin=True) for their own scoped quiz/student
    routes, but must not reach anything gated behind this dependency.
    """
    if not current_user.is_admin or current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Organization admin access required")
    return current_user
