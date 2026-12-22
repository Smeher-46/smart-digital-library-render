"""Phase 2 auth tests: refresh rotation/reuse, logout, password reset,
password change, and Alembic migrations.

Reset tokens are captured through an in-memory mailer injected via the
``get_mailer`` dependency override — the API itself never returns them.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select

from app.db.base import Base
from app.main import app as fastapi_app
from app.models.models import PasswordResetToken, RefreshToken
from app.services.mailer import InMemoryMailer, get_mailer
import app.models  # noqa: F401

BACKEND_DIR = Path(__file__).resolve().parent.parent
EMAIL = "reader@example.com"
PASSWORD = "password123"


def register(client, email=EMAIL, password=PASSWORD):
    response = client.post("/api/v1/auth/register", json={
        "email": email, "password": password, "full_name": "Demo Reader"})
    assert response.status_code == 201, response.text


def login(client, email=EMAIL, password=PASSWORD):
    response = client.post("/api/v1/auth/login",
                           json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture()
def mailer(client):
    """Capture outgoing reset e-mails instead of sending them."""
    capture = InMemoryMailer()
    fastapi_app.dependency_overrides[get_mailer] = lambda: capture
    yield capture
    fastapi_app.dependency_overrides.pop(get_mailer, None)


# --- Refresh tokens -------------------------------------------------------

def test_login_returns_refresh_token_and_stores_only_hash(client, db_session):
    register(client)
    body = login(client)
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["refresh_token"]
    assert body["refresh_token"] != body["access_token"]
    stored = db_session.scalars(select(RefreshToken)).all()
    assert len(stored) == 1
    assert stored[0].token_hash != body["refresh_token"]
    assert len(stored[0].token_hash) == 64  # SHA-256 hex
    assert stored[0].revoked is False and stored[0].family_id


def test_refresh_rotation_and_old_token_rejected(client):
    register(client)
    first = login(client)
    rotated = client.post("/api/v1/auth/refresh",
                          json={"refresh_token": first["refresh_token"]})
    assert rotated.status_code == 200, rotated.text
    second = rotated.json()
    assert second["access_token"] and second["refresh_token"]
    assert second["refresh_token"] != first["refresh_token"]
    # The new access token works.
    me = client.get("/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {second['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == EMAIL
    # The rotated (old) token no longer works.
    reuse = client.post("/api/v1/auth/refresh",
                        json={"refresh_token": first["refresh_token"]})
    assert reuse.status_code == 401


def test_refresh_reuse_revokes_all_sessions(client):
    register(client)
    session_a = login(client)
    session_b = login(client)  # second device/session, same user
    rotated = client.post("/api/v1/auth/refresh",
                          json={"refresh_token": session_a["refresh_token"]})
    assert rotated.status_code == 200
    newest = rotated.json()["refresh_token"]
    # Replaying the rotated token is reuse: everything is revoked.
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": session_a["refresh_token"]}
                       ).status_code == 401
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": newest}).status_code == 401
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": session_b["refresh_token"]}
                       ).status_code == 401
    # The user can still sign in afresh.
    assert login(client)["refresh_token"]


def test_logout_revokes_and_is_idempotent(client):
    register(client)
    tokens = login(client)
    out = client.post("/api/v1/auth/logout",
                      json={"refresh_token": tokens["refresh_token"]})
    assert out.status_code == 200 and out.json() == {"detail": "Logged out"}
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}
                       ).status_code == 401
    # Repeating logout, and logging out an unknown token, also succeed.
    assert client.post("/api/v1/auth/logout",
                       json={"refresh_token": tokens["refresh_token"]}
                       ).status_code == 200
    assert client.post("/api/v1/auth/logout",
                       json={"refresh_token": "not-a-real-token"}
                       ).status_code == 200


def test_invalid_and_expired_refresh_tokens(client, db_session):
    register(client)
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": "not-a-real-token"}
                       ).status_code == 401
    tokens = login(client)
    record = db_session.scalar(select(RefreshToken))
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}
                       ).status_code == 401


# --- Password reset -------------------------------------------------------

def test_password_reset_request_is_generic(client, mailer):
    register(client)
    existing = client.post("/api/v1/auth/password-reset/request",
                           json={"email": EMAIL})
    missing = client.post("/api/v1/auth/password-reset/request",
                          json={"email": "nobody@example.com"})
    assert existing.status_code == missing.status_code == 200
    assert existing.json() == missing.json()
    # Only the real account produced an e-mail, and no token is in either
    # API response.
    assert [m.to for m in mailer.outbox] == [EMAIL]
    assert mailer.outbox[0].reset_token not in existing.text
    assert mailer.outbox[0].reset_token not in missing.text


def test_password_reset_confirm_flow(client, mailer):
    register(client)
    tokens = login(client)
    client.post("/api/v1/auth/password-reset/request", json={"email": EMAIL})
    reset_token = mailer.outbox[-1].reset_token

    confirm = client.post("/api/v1/auth/password-reset/confirm", json={
        "token": reset_token, "new_password": "new-password-456"})
    assert confirm.status_code == 200, confirm.text

    # Token is single-use.
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": reset_token, "new_password": "another-password-789"}
    ).status_code == 400
    # Old password fails, new password succeeds.
    assert client.post("/api/v1/auth/login", json={
        "email": EMAIL, "password": PASSWORD}).status_code == 401
    assert login(client, password="new-password-456")["access_token"]
    # Refresh tokens issued before the reset are revoked.
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}
                       ).status_code == 401


def test_password_reset_new_request_invalidates_previous(client, mailer):
    register(client)
    client.post("/api/v1/auth/password-reset/request", json={"email": EMAIL})
    first_token = mailer.outbox[-1].reset_token
    client.post("/api/v1/auth/password-reset/request", json={"email": EMAIL})
    second_token = mailer.outbox[-1].reset_token
    assert first_token != second_token
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": first_token, "new_password": "new-password-456"}
    ).status_code == 400
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": second_token, "new_password": "new-password-456"}
    ).status_code == 200


def test_password_reset_expired_and_invalid_tokens(client, mailer, db_session):
    register(client)
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": "not-a-real-token", "new_password": "new-password-456"}
    ).status_code == 400
    client.post("/api/v1/auth/password-reset/request", json={"email": EMAIL})
    reset_token = mailer.outbox[-1].reset_token
    record = db_session.scalar(select(PasswordResetToken))
    assert record.token_hash != reset_token  # hashed at rest
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": reset_token, "new_password": "new-password-456"}
    ).status_code == 400
    # Short passwords are rejected with the registration policy (422).
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "token": reset_token, "new_password": "short"}).status_code == 422


def test_password_change_revokes_refresh_tokens(client):
    register(client)
    tokens = login(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    wrong = client.post("/api/v1/auth/password/change", headers=headers, json={
        "current_password": "wrong-password", "new_password": "new-password-456"})
    assert wrong.status_code == 400
    changed = client.post("/api/v1/auth/password/change", headers=headers, json={
        "current_password": PASSWORD, "new_password": "new-password-456"})
    assert changed.status_code == 200, changed.text
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}
                       ).status_code == 401
    assert client.post("/api/v1/auth/login", json={
        "email": EMAIL, "password": PASSWORD}).status_code == 401
    assert login(client, password="new-password-456")["access_token"]


# --- Migrations -----------------------------------------------------------

def _alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def test_alembic_upgrade_head_matches_models(tmp_path):
    url = f"sqlite:///{tmp_path}/migrated.db"
    config = _alembic_config(url)
    command.upgrade(config, "head")

    engine = create_engine(url)
    inspector = inspect(engine)
    migrated_tables = set(inspector.get_table_names()) - {"alembic_version"}
    assert migrated_tables == set(Base.metadata.tables)
    for table_name, table in Base.metadata.tables.items():
        migrated_columns = {c["name"] for c in inspector.get_columns(table_name)}
        assert migrated_columns == {c.name for c in table.columns}, table_name
    engine.dispose()

    # Downgrade to base drops everything; upgrading again restores it.
    command.downgrade(config, "base")
    engine = create_engine(url)
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(url)
    assert "refresh_tokens" in inspect(engine).get_table_names()
    assert "password_reset_tokens" in inspect(engine).get_table_names()
    engine.dispose()


def test_alembic_phase1_then_phase2_upgrade(tmp_path):
    """The Phase 1 revision has no auth-token tables; head adds them."""
    url = f"sqlite:///{tmp_path}/staged.db"
    config = _alembic_config(url)
    command.upgrade(config, "0001_phase1")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert "users" in tables and "refresh_tokens" not in tables
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert {"refresh_tokens", "password_reset_tokens"} <= tables
    engine.dispose()
