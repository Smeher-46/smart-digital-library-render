"""Password hashing (bcrypt), JWT access tokens, and opaque token helpers.

Refresh and password-reset tokens are opaque random strings. Only their
SHA-256 hashes are stored in the database, so a database leak does not
expose usable tokens; the plaintext is shown to the client exactly once.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from jwt.exceptions import InvalidTokenError  # noqa: F401  (re-exported for callers)

from app.core.config import settings


def _pre_hash(password: str) -> bytes:
    # bcrypt only uses the first 72 bytes; pre-hashing avoids silent truncation.
    return hashlib.sha256(password.encode("utf-8")).hexdigest().encode("ascii")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_pre_hash(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(_pre_hash(password), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(subject: str | int, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(subject),
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_access_token(token: str) -> dict:
    """Raise jwt.InvalidTokenError if the token is invalid or expired."""
    return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])


def generate_opaque_token() -> str:
    """Return a new high-entropy opaque token (refresh / password reset)."""
    return secrets.token_urlsafe(48)


def hash_opaque_token(token: str) -> str:
    """SHA-256 hex digest of an opaque token, as stored at rest.

    A fast hash is appropriate here (unlike passwords) because the token
    itself carries 384 bits of entropy and is not human-chosen.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
