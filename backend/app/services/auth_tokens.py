"""Refresh-token and password-reset-token lifecycle (Phase 2).

Refresh tokens:
- Opaque random strings; only SHA-256 hashes are stored.
- Rotated on every use, staying in the same ``family_id`` (login session).
- Presenting an already-revoked token is treated as reuse (possible
  theft): every refresh token for that user is revoked.
- Logout, password reset, and password change revoke tokens as documented
  on each function.

Password-reset tokens:
- Opaque, hashed at rest, single-use, short-lived.
- Requesting a new one invalidates any outstanding ones for that user.

Functions flush but do not commit; the calling endpoint owns the
transaction, except where noted.
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import generate_opaque_token, hash_opaque_token
from app.models.models import PasswordResetToken, RefreshToken, User

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; everything is stored as UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


# --- Refresh tokens -------------------------------------------------------

def issue_refresh_token(db: Session, user: User, family_id: str | None = None) -> str:
    """Create a refresh token for ``user`` and return its plaintext once."""
    plaintext = generate_opaque_token()
    db.add(RefreshToken(
        user_id=user.id,
        token_hash=hash_opaque_token(plaintext),
        family_id=family_id or uuid.uuid4().hex,
        expires_at=_now() + timedelta(days=settings.refresh_token_expire_days),
        revoked=False,
    ))
    db.flush()
    return plaintext


def revoke_all_refresh_tokens(db: Session, user_id: int, reason: str) -> None:
    """Revoke every still-active refresh token belonging to a user."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked.is_(False))
        .values(revoked=True, revoked_reason=reason, revoked_at=_now())
    )
    db.flush()


class RefreshTokenError(Exception):
    """Raised when a presented refresh token cannot be rotated."""


def rotate_refresh_token(db: Session, presented: str) -> tuple[User, str]:
    """Validate ``presented``, revoke it, and issue its replacement.

    Returns ``(user, new_plaintext_token)``. Raises ``RefreshTokenError``
    for unknown, expired, or reused tokens. Reuse of a revoked token
    revokes all of the user's refresh tokens before raising; that
    revocation is committed here so it survives the error response.
    """
    record = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(presented)))
    if record is None:
        raise RefreshTokenError("Invalid refresh token")
    if record.revoked:
        # A rotated/logged-out token was presented again: possible theft.
        # Revoke every session for the user, then refuse.
        logger.warning(
            "Refresh-token reuse detected for user %s (family %s); "
            "revoking all of the user's refresh tokens.",
            record.user_id, record.family_id)
        revoke_all_refresh_tokens(db, record.user_id, reason="reuse_detected")
        db.commit()
        raise RefreshTokenError("Invalid refresh token")
    if _as_utc(record.expires_at) <= _now():
        record.revoked = True
        record.revoked_reason = "expired"
        record.revoked_at = _now()
        db.commit()
        raise RefreshTokenError("Invalid refresh token")

    user = db.get(User, record.user_id)
    if user is None:  # pragma: no cover - FK cascade normally prevents this
        raise RefreshTokenError("Invalid refresh token")

    new_plaintext = issue_refresh_token(db, user, family_id=record.family_id)
    replacement = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_opaque_token(new_plaintext)))
    record.revoked = True
    record.revoked_reason = "rotated"
    record.revoked_at = _now()
    record.replaced_by_id = replacement.id if replacement else None
    db.flush()
    return user, new_plaintext


def revoke_refresh_token(db: Session, presented: str) -> None:
    """Revoke the presented token if it exists (logout; idempotent)."""
    record = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(presented)))
    if record is not None and not record.revoked:
        record.revoked = True
        record.revoked_reason = "logout"
        record.revoked_at = _now()
        db.flush()


# --- Password-reset tokens ------------------------------------------------

def create_password_reset_token(db: Session, user: User) -> str:
    """Invalidate outstanding reset tokens and issue a fresh one."""
    now = _now()
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.invalidated_at.is_(None),
        )
        .values(invalidated_at=now)
    )
    plaintext = generate_opaque_token()
    db.add(PasswordResetToken(
        user_id=user.id,
        token_hash=hash_opaque_token(plaintext),
        expires_at=now + timedelta(minutes=settings.password_reset_token_expire_minutes),
    ))
    db.flush()
    return plaintext


class PasswordResetTokenError(Exception):
    """Raised when a presented password-reset token is not usable."""


def consume_password_reset_token(db: Session, presented: str) -> User:
    """Validate and consume a reset token, returning its user.

    The token is marked used in the same transaction as the password
    change performed by the caller, so it cannot be replayed.
    """
    record = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_opaque_token(presented)))
    if (
        record is None
        or record.used_at is not None
        or record.invalidated_at is not None
        or _as_utc(record.expires_at) <= _now()
    ):
        raise PasswordResetTokenError("Invalid or expired password reset token")
    user = db.get(User, record.user_id)
    if user is None:  # pragma: no cover - FK cascade normally prevents this
        raise PasswordResetTokenError("Invalid or expired password reset token")
    record.used_at = _now()
    db.flush()
    return user
