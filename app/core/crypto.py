"""
Symmetric encryption for secrets we have to store at rest but never want
sitting in the database as plaintext -- currently just each organization's
SMTP app password (see OrganizationEmailSettings in app/models/organization.py
and PUT /admin/organization/email-settings in app/routers/organization.py).

Uses Fernet (AES-128-CBC + HMAC, from the `cryptography` package, already a
project dependency -- see requirements.txt). The Fernet key is derived from
SECRET_KEY (the same secret already used to sign JWTs, see
app/core/security.py) via SHA-256, so there's no second secret to
provision/rotate separately -- rotating SECRET_KEY would also invalidate any
encrypted SMTP passwords, same as it already invalidates every issued JWT
today.

This is NOT meant for passwords users log in with (those stay bcrypt-hashed
and one-way, see hash_password/verify_password in app/core/security.py) --
only for secrets we must be able to get back out in plaintext to actually
use (here: to log into the org's SMTP server).
"""

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()

_SECRET_KEY = os.getenv("SECRET_KEY", "supersecretkey_change_in_production")


def _fernet() -> Fernet:
    # Fernet requires a 32-byte urlsafe-base64 key -- derive one
    # deterministically from SECRET_KEY (whatever length/format it is)
    # rather than requiring a second env var to manage.
    digest = hashlib.sha256(_SECRET_KEY.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    """Returns an opaque encrypted string, safe to store in the DB."""
    if not plaintext:
        return ""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Reverses encrypt_secret(). Returns "" for empty/invalid input rather
    than raising -- a corrupted or pre-encryption-era value should degrade
    to "not configured" (see get_org_smtp_config in
    app/services/org_email.py) instead of 500ing every email send."""
    if not ciphertext:
        return ""
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""
