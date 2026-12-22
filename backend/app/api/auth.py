"""Authentication endpoints.

Phase 1: register, login, current user.
Phase 2: refresh-token rotation, logout, password reset, password change.
Phase 4: account deletion (hard delete, for Google Play compliance).
Login keeps its Phase 1 fields and gains ``refresh_token`` additively.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models.models import (
    Borrowing,
    Favourite,
    Notification,
    PasswordResetToken,
    PrintingRequest,
    RefreshToken,
    User,
)
from app.schemas.schemas import (
    AccountDeletionRequest,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    PasswordChangeRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services.auth_tokens import (
    PasswordResetTokenError,
    RefreshTokenError,
    consume_password_reset_token,
    create_password_reset_token,
    issue_refresh_token,
    revoke_all_refresh_tokens,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.services.mailer import Mailer, get_mailer
from app.services.uploads import PRINTING_CONTENT_TYPES, delete_stored_file, printing_dir

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# Identical response whether or not the e-mail is registered, so the
# endpoint cannot be used to enumerate accounts.
_PASSWORD_RESET_GENERIC = (
    "If an account exists for that email, password reset instructions "
    "have been sent."
)


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> User:
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(email=email, full_name=payload.full_name.strip(),
                hashed_password=hash_password(payload.password), role="user")
    db.add(user)
    db.flush()
    db.add(Notification(user_id=user.id, title="Welcome to the Smart Digital Library",
                        message="Your account is ready. Happy reading!"))
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    refresh_token = issue_refresh_token(db, user)
    db.commit()
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Exchange a refresh token for a new access + refresh token pair.

    The presented token is revoked (rotation). Presenting an already
    revoked token is treated as reuse and revokes all of the user's
    refresh tokens. Unknown/expired/reused tokens all return 401.
    """
    try:
        user, new_refresh_token = rotate_refresh_token(db, payload.refresh_token)
    except RefreshTokenError:
        db.rollback()
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    db.commit()
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=new_refresh_token,
        token_type="bearer",
    )


@router.post("/logout", response_model=MessageResponse)
def logout(payload: LogoutRequest, db: Session = Depends(get_db)) -> MessageResponse:
    """Revoke the presented refresh token. Idempotent and generic: the
    response is the same whether the token existed or not. The access
    token itself is stateless and simply expires; clients discard both.
    """
    revoke_refresh_token(db, payload.refresh_token)
    db.commit()
    return MessageResponse(detail="Logged out")


@router.post("/password-reset/request", response_model=MessageResponse)
def password_reset_request(
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
    mailer: Mailer = Depends(get_mailer),
) -> MessageResponse:
    """Request a password reset. Always returns the same generic success
    response, whether or not the e-mail is registered. The token is
    delivered by e-mail only and never appears in the response.
    """
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is not None:
        token = create_password_reset_token(db, user)
        db.commit()
        try:
            mailer.send_password_reset(user.email, token)
        except Exception:  # delivery failure must not leak account existence
            logger.exception("Failed to send password-reset e-mail")
    return MessageResponse(detail=_PASSWORD_RESET_GENERIC)


@router.post("/password-reset/confirm", response_model=MessageResponse)
def password_reset_confirm(
    payload: PasswordResetConfirmRequest, db: Session = Depends(get_db)
) -> MessageResponse:
    """Set a new password using a reset token. The token is single-use;
    all refresh tokens are revoked, so every session must sign in again.
    """
    try:
        user = consume_password_reset_token(db, payload.token)
    except PasswordResetTokenError:
        db.rollback()
        raise HTTPException(
            status_code=400, detail="Invalid or expired password reset token")
    user.hashed_password = hash_password(payload.new_password)
    revoke_all_refresh_tokens(db, user.id, reason="password_reset")
    db.commit()
    return MessageResponse(
        detail="Password has been reset. Please sign in again.")


@router.post("/password/change", response_model=MessageResponse)
def password_change(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Change the signed-in user's password. All refresh tokens (including
    the current session's) are revoked, so clients must sign in again.
    """
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    current_user.hashed_password = hash_password(payload.new_password)
    revoke_all_refresh_tokens(db, current_user.id, reason="password_change")
    db.commit()
    return MessageResponse(
        detail="Password has been changed. Please sign in again.")


@router.post("/delete-account", response_model=MessageResponse)
def delete_account(
    payload: AccountDeletionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Permanently delete the signed-in user's account (Phase 4).

    The current password must be re-entered as confirmation; a wrong
    password returns 400 (the same convention as password change) and
    leaves the account completely untouched. This is a POST rather
    than ``DELETE /auth/me`` because DELETE request bodies are dropped
    by some clients/proxies and need workarounds in Retrofit; the
    contract mirrors ``POST /auth/password/change``.

    Deletion is a hard delete in a single database transaction: refresh
    tokens, password-reset tokens, favourites, notifications, returned
    borrowing history, printing requests and finally the user row are
    all removed, so no personal data is retained and the e-mail address
    becomes available for a fresh registration. Outstanding access
    tokens stop working immediately because ``get_current_user`` loads
    the user from the database on every request.

    Two situations block deletion with 409, leaving the account intact:
    the user still has books on loan (they must be returned first, so
    library stock is never stranded), and the user is the last admin
    (another admin must be appointed first, so the library is never
    left without one). Non-last admins may delete their own account.
    """
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    user_id = current_user.id

    # Lock the relevant user rows for the rest of the transaction
    # (PostgreSQL; SQLite serialises writers and ignores FOR UPDATE).
    # For an admin, locking every admin row in id order serialises
    # concurrent admin self-deletions, so two admins cannot both pass
    # the last-admin check and leave the library with none. Locking
    # the user's own row also blocks concurrent inserts that reference
    # it (borrowings, favourites, ...) until the deletion commits.
    if current_user.role == "admin":
        admin_ids = list(db.scalars(
            select(User.id).where(User.role == "admin")
            .order_by(User.id).with_for_update()))
        if len(admin_ids) <= 1:
            raise HTTPException(
                status_code=409,
                detail="You are the last admin, so your account cannot be "
                       "deleted. Appoint another admin first.")
    else:
        db.scalar(select(User.id).where(User.id == user_id).with_for_update())

    active_borrowings = db.scalar(
        select(func.count()).select_from(Borrowing).where(
            Borrowing.user_id == user_id, Borrowing.status == "active")) or 0
    if active_borrowings:
        raise HTTPException(
            status_code=409,
            detail=f"You still have {active_borrowings} borrowed "
                   f"book{'s' if active_borrowings != 1 else ''} to return. "
                   "Please return all borrowed books before deleting "
                   "your account.")

    # Remember the uploaded printing files so they can be removed from
    # disk once the transaction has committed (see below).
    printing_file_names = list(db.scalars(
        select(PrintingRequest.file_stored_name).where(
            PrintingRequest.user_id == user_id,
            PrintingRequest.file_stored_name.is_not(None))))

    # One transaction for the whole cascade. Rows are deleted
    # explicitly (rather than relying only on ORM/FK cascades) so the
    # full extent of the erasure is visible here. Refresh tokens are
    # deleted outright, not merely revoked, so no token hashes remain.
    # Their self-referential replaced_by_id links are cleared first so
    # the bulk delete cannot trip its own foreign key.
    db.execute(update(RefreshToken)
               .where(RefreshToken.user_id == user_id)
               .values(replaced_by_id=None))
    for model in (RefreshToken, PasswordResetToken, Favourite, Notification,
                  Borrowing, PrintingRequest):
        db.execute(delete(model).where(model.user_id == user_id))
    db.delete(current_user)
    db.commit()

    # Files are deleted only after the commit succeeds: if the
    # transaction fails and rolls back, the account and its printing
    # requests are intact and their files are still there, so the user
    # can simply retry. The reverse order could destroy documents
    # belonging to an account that still exists. If a file removal
    # fails here, the account is already gone and the worst case is an
    # orphaned file with no database record pointing at it; that is
    # logged for manual clean-up rather than failing the request.
    for stored_name in printing_file_names:
        try:
            delete_stored_file(printing_dir(), stored_name,
                               set(PRINTING_CONTENT_TYPES))
        except OSError:
            logger.exception(
                "Account %s deleted but printing file %s could not be "
                "removed; manual clean-up required", user_id, stored_name)

    return MessageResponse(detail="Your account has been deleted.")


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> User:
    return current_user
