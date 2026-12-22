"""Phase 4 tests: account deletion (hard delete) for Google Play
compliance.

Contract under test: ``POST /api/v1/auth/delete-account``,
authenticated, body ``{"current_password": ...}``. Wrong password
400, active borrowings / last admin 409, success 200
``{"detail": "Your account has been deleted."}``.

Uploads go to a per-test temporary UPLOAD_DIR, as in Phase 3.
"""
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.main import app as fastapi_app
from app.models.models import (
    Book,
    Borrowing,
    Favourite,
    Notification,
    PasswordResetToken,
    PrintingRequest,
    RefreshToken,
    User,
)
from app.services.mailer import InMemoryMailer, get_mailer

EMAIL = "reader@example.com"
PASSWORD = "password123"
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

# Every table that holds per-user rows and must be emptied by deletion.
USER_TABLES = (RefreshToken, PasswordResetToken, Favourite, Notification,
               Borrowing, PrintingRequest)


@pytest.fixture()
def upload_dir(tmp_path, monkeypatch):
    directory = tmp_path / "uploads"
    monkeypatch.setattr(settings, "upload_dir", str(directory))
    return directory


@pytest.fixture()
def mailer(client):
    capture = InMemoryMailer()
    fastapi_app.dependency_overrides[get_mailer] = lambda: capture
    yield capture
    fastapi_app.dependency_overrides.pop(get_mailer, None)


def register(client, email=EMAIL, password=PASSWORD, full_name="Demo Reader"):
    response = client.post("/api/v1/auth/register", json={
        "email": email, "password": password, "full_name": full_name})
    assert response.status_code == 201, response.text
    return response.json()


def login(client, email=EMAIL, password=PASSWORD):
    response = client.post("/api/v1/auth/login",
                           json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def headers_for(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def delete_account(client, headers, password=PASSWORD):
    return client.post("/api/v1/auth/delete-account", headers=headers,
                       json={"current_password": password})


def user_id_for(db_session, email=EMAIL):
    return db_session.scalar(select(User.id).where(User.email == email))


def row_counts(db_session, user_id):
    return {
        model.__tablename__: db_session.scalar(
            select(func.count()).select_from(model)
            .where(model.user_id == user_id)) or 0
        for model in USER_TABLES
    }


def books(db_session):
    return list(db_session.scalars(select(Book).order_by(Book.id)))


def build_rich_account(client, db_session, mailer):
    """A user with a row in every per-user table plus an uploaded
    printing file and a returned borrowing. Returns (tokens, user_id,
    printing_file_path, reset_token)."""
    register(client)
    tokens = login(client)
    headers = headers_for(tokens)
    user_id = user_id_for(db_session)
    first_book, second_book = books(db_session)

    # Favourite.
    assert client.post(f"/api/v1/favourites/{first_book.id}",
                       headers=headers).status_code == 201
    # Returned borrowing history (borrow, then return).
    borrowed = client.post("/api/v1/borrowings", headers=headers,
                           json={"book_id": second_book.id})
    assert borrowed.status_code == 201, borrowed.text
    returned = client.post(
        f"/api/v1/borrowings/{borrowed.json()['id']}/return", headers=headers)
    assert returned.status_code == 200, returned.text
    # Printing request with an uploaded file, plus a file-less one.
    uploaded = client.post(
        "/api/v1/printing/upload", headers=headers, data={"pages": "2"},
        files={"file": ("essay.pdf", PDF_BYTES, "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    plain = client.post("/api/v1/printing", headers=headers,
                        json={"document_name": "notes.pdf", "pages": 1})
    assert plain.status_code == 201, plain.text
    # Outstanding password-reset token (captured via the mailer).
    assert client.post("/api/v1/auth/password-reset/request",
                       json={"email": EMAIL}).status_code == 200
    reset_token = mailer.outbox[-1].reset_token
    # A second session, so more than one refresh token exists.
    login(client)

    stored_name = db_session.scalar(
        select(PrintingRequest.file_stored_name)
        .where(PrintingRequest.user_id == user_id,
               PrintingRequest.file_stored_name.is_not(None)))
    assert stored_name
    counts = row_counts(db_session, user_id)
    assert all(count >= 1 for count in counts.values()), counts
    assert counts["refresh_tokens"] == 2
    assert counts["printing_requests"] == 2
    return tokens, user_id, stored_name, reset_token


def test_delete_account_requires_auth_and_password(client, user_headers):
    # No bearer token -> 401; missing/empty password -> 422.
    assert client.post("/api/v1/auth/delete-account",
                       json={"current_password": PASSWORD}).status_code == 401
    assert client.post("/api/v1/auth/delete-account",
                       headers=user_headers, json={}).status_code == 422
    assert delete_account(client, user_headers, password="").status_code == 422
    # Account untouched.
    assert client.get("/api/v1/auth/me", headers=user_headers).status_code == 200


def test_wrong_password_leaves_account_completely_intact(
        client, db_session, mailer, upload_dir):
    tokens, user_id, stored_name, _ = build_rich_account(
        client, db_session, mailer)
    headers = headers_for(tokens)
    counts_before = row_counts(db_session, user_id)
    printing_file = upload_dir / "printing" / stored_name
    assert printing_file.exists()

    response = delete_account(client, headers, password="wrong-password")
    assert response.status_code == 400, response.text
    assert response.json() == {"detail": "Current password is incorrect"}

    # Nothing changed: user row, every per-user table, and the file.
    assert db_session.get(User, user_id) is not None
    assert row_counts(db_session, user_id) == counts_before
    assert printing_file.read_bytes() == PDF_BYTES
    # The account still works end to end.
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert login(client)["access_token"]


def test_successful_deletion_cascade_and_tokens_rejected(
        client, db_session, mailer, upload_dir):
    tokens, user_id, stored_name, reset_token = build_rich_account(
        client, db_session, mailer)
    headers = headers_for(tokens)
    printing_file = upload_dir / "printing" / stored_name
    assert printing_file.exists()
    available_before = {b.id: b.available_copies for b in books(db_session)}

    # A second user whose data must survive the first user's deletion.
    register(client, email="other@example.com", full_name="Other Reader")
    other_tokens = login(client, email="other@example.com")
    other_id = user_id_for(db_session, "other@example.com")
    assert client.post(f"/api/v1/favourites/{books(db_session)[0].id}",
                       headers=headers_for(other_tokens)).status_code == 201

    # Rotate once so a replaced_by_id chain exists among the refresh
    # tokens being deleted; the newest token must die with the account.
    rotated = client.post("/api/v1/auth/refresh",
                          json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200, rotated.text
    newest_refresh = rotated.json()["refresh_token"]

    response = delete_account(client, headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"detail": "Your account has been deleted."}

    # Hard delete verified in the database: user and every per-user
    # row (tokens, favourites, notifications, returned borrowing
    # history, printing requests) are gone; the file is off disk.
    assert db_session.get(User, user_id) is None
    assert row_counts(db_session, user_id) == {
        model.__tablename__: 0 for model in USER_TABLES}
    assert not printing_file.exists()
    assert not list((upload_dir / "printing").iterdir())
    # Catalogue availability is unaffected (the loan had been returned).
    assert {b.id: b.available_copies for b in books(db_session)} == available_before
    # The other user is untouched.
    assert db_session.get(User, other_id) is not None
    assert row_counts(db_session, other_id)["favourites"] == 1
    assert client.get("/api/v1/auth/me",
                      headers=headers_for(other_tokens)).status_code == 200

    # Old credentials and every old token are rejected.
    assert client.post("/api/v1/auth/login", json={
        "email": EMAIL, "password": PASSWORD}).status_code == 401
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={
        "refresh_token": newest_refresh}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={
        "refresh_token": tokens["refresh_token"]}).status_code == 401
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": reset_token, "new_password": "new-password-456"}
    ).status_code == 400

    # The e-mail address is reusable for a fresh, empty account, and
    # the old access token still does not authenticate as anyone.
    register(client)
    fresh_tokens = login(client)
    fresh_headers = headers_for(fresh_tokens)
    me = client.get("/api/v1/auth/me", headers=fresh_headers)
    assert me.status_code == 200 and me.json()["email"] == EMAIL
    assert client.get("/api/v1/favourites", headers=fresh_headers).json() == []
    assert client.get("/api/v1/borrowings/me", headers=fresh_headers).json() == []
    assert client.get("/api/v1/printing/me", headers=fresh_headers).json() == []
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_active_borrowing_blocks_deletion_until_returned(
        client, db_session, upload_dir):
    register(client)
    tokens = login(client)
    headers = headers_for(tokens)
    user_id = user_id_for(db_session)
    book = books(db_session)[0]

    borrowed = client.post("/api/v1/borrowings", headers=headers,
                           json={"book_id": book.id})
    assert borrowed.status_code == 201, borrowed.text

    blocked = delete_account(client, headers)
    assert blocked.status_code == 409, blocked.text
    assert "return" in blocked.json()["detail"].lower()
    # Account completely intact and still usable.
    assert db_session.get(User, user_id) is not None
    assert row_counts(db_session, user_id)["borrowings"] == 1
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert login(client)["access_token"]

    # Return the book; deletion now succeeds and history is erased.
    assert client.post(
        f"/api/v1/borrowings/{borrowed.json()['id']}/return",
        headers=headers).status_code == 200
    assert delete_account(client, headers).status_code == 200
    assert db_session.get(User, user_id) is None
    assert row_counts(db_session, user_id)["borrowings"] == 0


def test_last_admin_cannot_delete_own_account(client, db_session, admin_headers):
    admin_id = user_id_for(db_session, "admin@example.com")
    # conftest's admin_headers registers with the default password.
    response = delete_account(client, admin_headers)
    assert response.status_code == 409, response.text
    assert "last admin" in response.json()["detail"].lower()
    # Account intact and still an admin.
    admin = db_session.get(User, admin_id)
    assert admin is not None and admin.role == "admin"
    assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/admin/stats", headers=admin_headers).status_code == 200


def test_non_last_admin_can_delete_own_account(client, db_session, admin_headers):
    # Promote a second user to admin, so the first is no longer last.
    register(client, email="second-admin@example.com", full_name="Second Admin")
    second = db_session.scalar(
        select(User).where(User.email == "second-admin@example.com"))
    second.role = "admin"
    db_session.commit()
    first_admin_id = user_id_for(db_session, "admin@example.com")

    response = delete_account(client, admin_headers)
    assert response.status_code == 200, response.text
    assert db_session.get(User, first_admin_id) is None
    assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 401
    # The remaining admin is unaffected.
    remaining = db_session.scalar(
        select(User).where(User.email == "second-admin@example.com"))
    assert remaining is not None and remaining.role == "admin"
    second_tokens = login(client, email="second-admin@example.com")
    assert client.get("/api/v1/admin/stats",
                      headers=headers_for(second_tokens)).status_code == 200


def test_printing_file_removal_failure_does_not_block_deletion(
        client, db_session, upload_dir, monkeypatch):
    """Files are removed after the DB commit; a removal failure is
    logged for manual clean-up but cannot resurrect the account."""
    register(client)
    headers = headers_for(login(client))
    user_id = user_id_for(db_session)
    uploaded = client.post(
        "/api/v1/printing/upload", headers=headers, data={"pages": "1"},
        files={"file": ("essay.pdf", PDF_BYTES, "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    stored_name = db_session.scalar(
        select(PrintingRequest.file_stored_name)
        .where(PrintingRequest.user_id == user_id))
    printing_file = upload_dir / "printing" / stored_name
    assert printing_file.exists()

    def failing_delete(*args, **kwargs):
        raise OSError("simulated filesystem failure")

    monkeypatch.setattr("app.api.auth.delete_stored_file", failing_delete)
    response = delete_account(client, headers)
    assert response.status_code == 200, response.text
    assert db_session.get(User, user_id) is None
    assert row_counts(db_session, user_id)["printing_requests"] == 0
    # The orphaned file remains for the logged manual clean-up.
    assert printing_file.exists()
