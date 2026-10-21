"""Server-side verification of Google Identity Services ID tokens.

The frontend's GoogleSignInButton renders Google's own "Sign in with
Google" button via the Identity Services JS library and hands back an
opaque, signed `credential` (a JWT) once the user picks an account --
this module is the only place that verifies that JWT against Google's
public keys and pulls out the claims POST /auth/google in
app/routers/auth.py needs (app/routers/auth.py never talks to Google
directly). Requires the `google-auth` package (see requirements.txt).
"""
import os

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")

# A single shared Request/session for verify_oauth2_token's own HTTP calls
# (fetching + caching Google's public signing keys) -- there's no per-call
# state to isolate, so reusing this here avoids a fresh session on every
# sign-in.
_request = google_requests.Request()


class GoogleAuthError(Exception):
    """Raised for any Google credential that should surface as a 4xx to
    the client, never propagated as a raw exception -- see the try/except
    in POST /auth/google."""


def verify_google_id_token(credential: str) -> dict:
    """Verify `credential` (the JWT from GoogleSignInButton) and return
    its claims dict on success. Raises GoogleAuthError on any failure --
    bad signature, expired token, wrong audience, or the server missing
    GOOGLE_CLIENT_ID entirely.

    Claims of interest to callers: `sub` (stable per-Google-account ID,
    stored as User.google_id), `email`, `email_verified`, `name`.
    """
    if not GOOGLE_CLIENT_ID:
        raise GoogleAuthError("Google sign-in is not configured on the server")

    try:
        # verify_oauth2_token checks the signature against Google's
        # published keys, the expiry, and that `aud` matches
        # GOOGLE_CLIENT_ID -- a mismatched `aud` would mean the token was
        # issued for a different app's OAuth client.
        claims = id_token.verify_oauth2_token(credential, _request, GOOGLE_CLIENT_ID)
    except ValueError as e:
        raise GoogleAuthError("Invalid or expired Google credential") from e

    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise GoogleAuthError("Invalid token issuer")

    if not claims.get("email"):
        raise GoogleAuthError("Google account has no email")

    return claims
