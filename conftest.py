"""Test fixtures: isolated in-file SQLite database per test function."""
import os
import tempfile

# Point the app's own engine at a throwaway file before importing it, so test
# runs never touch a developer's local library.db.
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/app-test.db")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import get_db
from app.main import app as fastapi_app
from app.models.models import Book, Category, User
import app.models  # noqa: F401


@pytest.fixture()
def db_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSession()
    # Seed a category and two books (one with a single copy).
    category = Category(name="Fiction", description="Novels")
    session.add(category)
    session.flush()
    session.add_all([
        Book(title="1984", author="George Orwell", isbn="9780451524935",
             description="Dystopian classic", category_id=category.id,
             published_year=1949, total_copies=1, available_copies=1),
        Book(title="Pride and Prejudice", author="Jane Austen", isbn="9780141439518",
             description="Comedy of manners", category_id=category.id,
             published_year=1813, total_copies=3, available_copies=3),
    ])
    session.commit()
    yield session
    session.close()


@pytest.fixture()
def client(db_session):
    def override_get_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as test_client:
        yield test_client
    fastapi_app.dependency_overrides.clear()


def register_and_login(client, email="reader@example.com", password="password123", full_name="Demo Reader"):
    response = client.post("/api/v1/auth/register",
                           json={"email": email, "password": password, "full_name": full_name})
    assert response.status_code == 201, response.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture()
def user_headers(client):
    return register_and_login(client)


@pytest.fixture()
def admin_headers(client, db_session):
    headers = register_and_login(client, email="admin@example.com", full_name="Library Admin")
    admin = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    admin.role = "admin"
    db_session.commit()
    return headers
