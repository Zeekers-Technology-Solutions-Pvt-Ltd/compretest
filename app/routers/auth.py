import logging
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.database import get_db
from app.models.user import User, now_ist_naive
from app.models.organization import Organization
from app.schemas.user import (
    UserCreate, UserOut, Token, ChangePasswordRequest, GoogleAuthRequest,
    EmailOtpVerify, EmailOtpResendRequest,
)
from app.core.security import hash_password, verify_password, create_access_token, get_current_user
from app.core import imagekit_client, email_client
from app.services.google_oauth import verify_google_id_token, GoogleAuthError

router = APIRouter(prefix="/auth", tags=["Auth"])

MAX_PROFILE_PICTURE_BYTES = 5 * 1024 * 1024  # 5MB
ALLOWED_PROFILE_PICTURE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}

# Email verification (see User.is_email_verified/email_otp_* in
# app/models/user.py). A 6-digit code, bcrypt-hashed at rest, expiring
# after OTP_EXPIRE_MINUTES; OTP_RESEND_COOLDOWN_SECONDS throttles resend-otp
# so a submit button can't be mashed into a mail-bombing loop, and
# MAX_OTP_ATTEMPTS caps blind guesses against a stored code before the
# caller must request a fresh one.
OTP_EXPIRE_MINUTES = 10
OTP_RESEND_COOLDOWN_SECONDS = 60
MAX_OTP_ATTEMPTS = 5


def _generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _set_new_otp(user: User) -> str:
    """Generates a fresh code, stores its hash + a reset expiry/attempt
    counter on `user` (caller still needs to add/commit), and returns the
    plaintext code to email."""
    otp = _generate_otp()
    user.email_otp_hash = hash_password(otp)
    user.email_otp_expires_at = now_ist_naive() + timedelta(minutes=OTP_EXPIRE_MINUTES)
    user.email_otp_attempts = 0
    user.email_otp_last_sent_at = now_ist_naive()
    return otp


def _send_otp_email(background_tasks: BackgroundTasks, to_email: str, to_name: str, otp: str) -> None:
    """Fire-and-forget, same pattern as _safe_send_result_email in
    app/routers/user.py -- a slow/misconfigured SMTP server should never
    make register()/resend_otp() hang or fail the request. The account
    (and its stored OTP hash) already exists either way; a student whose
    email never arrives can always hit resend-otp again."""
    def _send():
        try:
            email_client.send_email_verification_otp(to_email, to_name, otp, OTP_EXPIRE_MINUTES)
        except Exception:
            # Never fail the request, but never hide it either: a silent
            # failure here is exactly why "no code arrived" was undiagnosable.
            logging.getLogger("uvicorn.error").exception(
                "Could not send verification code to %s (check SMTP_* settings in .env)", to_email
            )
    background_tasks.add_task(_send)


async def _user_out_with_org_logo(user: User, db: AsyncSession) -> UserOut:
    """Build a UserOut with organization_logo_url filled in.

    User.organization is a lazy relationship and these routes fetch User
    without eager-loading it, so touching user.organization directly here
    would hit SQLAlchemy's MissingGreenlet (same class of issue called out
    in app/routers/admin.py:get_quiz's docstring) -- a second explicit
    query is simpler and cheap (indexed lookup by primary key).
    """
    logo_url = None
    if user.organization_id is not None:
        org = await db.get(Organization, user.organization_id)
        logo_url = org.logo_url if org else None
    return UserOut.model_validate({
        **{column.name: getattr(user, column.name) for column in User.__table__.columns},
        "organization_logo_url": logo_url,
    })


@router.post("/register", response_model=UserOut, status_code=201)
async def register(data: UserCreate, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    data.email = data.email.strip().lower()
    existing = (await db.execute(select(User).where(
        (User.username == data.username) | (func.lower(User.email) == data.email)
    ))).scalars().all()
    email_owner = next((u for u in existing if (u.email or '').lower() == data.email), None)
    username_owner = next((u for u in existing if u.username == data.username), None)

    # A previous sign-up that never finished verifying (typo, lost email...) must
    # not lock the person out: refresh that pending account and send a new code.
    if (
        email_owner is not None
        and not email_owner.is_email_verified
        and email_owner.organization_id is None
        and (username_owner is None or username_owner.id == email_owner.id)
    ):
        email_owner.name = data.name
        email_owner.username = data.username
        email_owner.hashed_password = hash_password(data.password)
        otp = _set_new_otp(email_owner)
        db.add(email_owner)
        await db.commit()
        await db.refresh(email_owner)
        _send_otp_email(background_tasks, email_owner.email, email_owner.name, otp)
        return email_owner

    if email_owner is not None:
        raise HTTPException(status_code=400, detail="An account with this email already exists. Please sign in instead.")
    if username_owner is not None:
        raise HTTPException(status_code=400, detail="That username is already taken. Please choose another one.")

    user = User(
        name=data.name,
        username=data.username,
        email=data.email,
        hashed_password=hash_password(data.password),
        # Every new password account must verify its email before it can
        # log in -- see login() below and POST /auth/verify-email. Google
        # sign-ins (POST /auth/google) don't go through register() at all
        # and keep the column's true default, since Google already
        # verified that address.
        is_email_verified=False,
    )
    otp = _set_new_otp(user)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    _send_otp_email(background_tasks, user.email, user.name, otp)
    return user


async def _unique_username_from_email(db: AsyncSession, email: str) -> str:
    """Derive a username for a brand-new Google self-registration --
    users.username is unique/required (see app/models/user.py) but Google
    only gives us an email, so slugify the local-part and append a
    numeric suffix on collision."""
    base = re.sub(r"[^a-z0-9_.]", "", email.split("@")[0].lower()) or "user"
    candidate = base
    suffix = 0
    while True:
        result = await db.execute(select(User).where(User.username == candidate))
        if result.scalar_one_or_none() is None:
            return candidate
        suffix += 1
        candidate = f"{base}{suffix}"


@router.post("/google", response_model=Token)
async def google_auth(data: GoogleAuthRequest, db: AsyncSession = Depends(get_db)):
    """Self-register or log in via Google Identity Services (the
    GoogleSignInButton on /login and /register). Mirrors POST
    /auth/register + /auth/login: a first-time Google sign-in creates a
    student account exactly like /auth/register would -- organization_id
    NULL, role STUDENT -- just with hashed_password left NULL and
    google_id set instead of a password; an already-registered account is
    matched by google_id first, then by email (and linked if found by
    email only), and just logs in.
    """
    try:
        claims = verify_google_id_token(data.credential)
    except GoogleAuthError as e:
        raise HTTPException(status_code=401, detail=str(e))

    if not claims.get("email_verified", False):
        raise HTTPException(status_code=400, detail="Google account email is not verified")

    google_id = claims["sub"]
    email = claims["email"]
    name = claims.get("name") or email.split("@")[0]

    result = await db.execute(select(User).where(User.google_id == google_id))
    user = result.scalar_one_or_none()

    if user is None:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if user is not None:
            # Existing password-based (or org-created) account signing in
            # with Google for the first time -- link it instead of
            # creating a duplicate.
            user.google_id = google_id
            db.add(user)
            await db.commit()
            await db.refresh(user)

    if user is None:
        username = await _unique_username_from_email(db, email)
        user = User(
            name=name,
            username=username,
            email=email,
            hashed_password=None,
            google_id=google_id,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated")

    token = create_access_token({"sub": str(user.id)})
    return {"access_token": token, "token_type": "bearer", "user": await _user_out_with_org_logo(user, db)}


@router.post("/login", response_model=Token)
async def login(form: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.username == form.username))
    user = result.scalar_one_or_none()
    # Google-only accounts (hashed_password is NULL -- see POST
    # /auth/google) have nothing to check a password against here.
    if not user or not user.hashed_password or not verify_password(form.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Checked only after the password is confirmed correct, so a wrong
    # password never reveals verification status for a valid username.
    # detail is structured (not a plain string) so the frontend can tell
    # this apart from a generic credentials error and route straight to
    # /verify-email instead of just showing a red error banner -- see
    # Login.jsx's submit().
    if not user.is_email_verified:
        raise HTTPException(status_code=403, detail={"code": "email_not_verified", "email": user.email})

    token = create_access_token({"sub": str(user.id)})
    return {"access_token": token, "token_type": "bearer", "user": await _user_out_with_org_logo(user, db)}


@router.post("/verify-email", response_model=Token)
async def verify_email(data: EmailOtpVerify, db: AsyncSession = Depends(get_db)):
    """Confirms the code from POST /auth/register (or /auth/resend-otp)
    and, on success, logs the user straight in -- same Token shape as
    /auth/login, so the frontend can call setSession() and skip a
    redundant second login screen right after verifying."""
    result = await db.execute(select(User).where(User.email == data.email))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    if user.is_email_verified:
        # Already verified (e.g. a stale tab resubmitting) -- log them in
        # rather than erroring, since that's what they're trying to do.
        token = create_access_token({"sub": str(user.id)})
        return {"access_token": token, "token_type": "bearer", "user": await _user_out_with_org_logo(user, db)}

    if (
        not user.email_otp_hash
        or not user.email_otp_expires_at
        or now_ist_naive() > user.email_otp_expires_at
    ):
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    if user.email_otp_attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many incorrect attempts. Please request a new code.")

    if not verify_password(data.otp, user.email_otp_hash):
        user.email_otp_attempts += 1
        db.add(user)
        await db.commit()
        remaining = MAX_OTP_ATTEMPTS - user.email_otp_attempts
        if remaining <= 0:
            raise HTTPException(status_code=429, detail="Too many incorrect attempts. Please request a new code.")
        raise HTTPException(status_code=400, detail=f"Incorrect code. {remaining} attempt(s) remaining.")

    user.is_email_verified = True
    user.email_otp_hash = None
    user.email_otp_expires_at = None
    user.email_otp_attempts = 0
    user.email_otp_last_sent_at = None
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token({"sub": str(user.id)})
    return {"access_token": token, "token_type": "bearer", "user": await _user_out_with_org_logo(user, db)}


@router.post("/resend-otp", status_code=204)
async def resend_otp(data: EmailOtpResendRequest, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == data.email))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="We could not find a sign-up for this email. Please create an account first.")
    if user.is_email_verified:
        raise HTTPException(status_code=400, detail="This email is already registered and verified. Please sign in.")

    if user.email_otp_last_sent_at:
        elapsed = (now_ist_naive() - user.email_otp_last_sent_at).total_seconds()
        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
            raise HTTPException(status_code=429, detail=f"Please wait {wait}s before requesting another code.")

    otp = _set_new_otp(user)
    db.add(user)
    await db.commit()
    _send_otp_email(background_tasks, user.email, user.name, otp)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _user_out_with_org_logo(current_user, db)


@router.put("/change-password", status_code=204)
async def change_password(
    data: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # A Google-only account (see User.hashed_password in
    # app/models/user.py) has no password to check against -- this route
    # is for changing an existing password, not setting a first one for a
    # Google account, which has no current UI entry point yet.
    if not current_user.hashed_password or not verify_password(data.current_password, current_user.hashed_password):
        raise HTTPException(400, "Current password is incorrect")
    if len(data.new_password) < 6:
        raise HTTPException(400, "New password must be at least 6 characters")
    current_user.hashed_password = hash_password(data.new_password)
    db.add(current_user)
    await db.commit()


@router.post("/profile-picture", response_model=UserOut)
async def upload_profile_picture(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if file.content_type not in ALLOWED_PROFILE_PICTURE_TYPES:
        raise HTTPException(400, "Only JPEG, PNG, WEBP or GIF images are allowed")

    contents = await file.read()
    if not contents:
        raise HTTPException(400, "Uploaded file is empty")
    if len(contents) > MAX_PROFILE_PICTURE_BYTES:
        raise HTTPException(400, "Image must be smaller than 5MB")
    if not imagekit_client.is_valid_image(contents, file.content_type):
        raise HTTPException(400, "Image contents do not match the declared file type")

    try:
        url = imagekit_client.upload_profile_picture(contents, file.filename or "profile", current_user.id)
    except RuntimeError as e:
        raise HTTPException(500, str(e))

    current_user.profile_url = url
    db.add(current_user)
    await db.commit()
    await db.refresh(current_user)
    return await _user_out_with_org_logo(current_user, db)
