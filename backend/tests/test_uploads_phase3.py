"""Phase 3 tests: book-cover upload/serving, printing document upload
and download, and Alembic migration 0003.

Uploads always go to a per-test temporary UPLOAD_DIR (monkeypatched
settings), never into the repository's uploads/ directory.
"""
import base64
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text

from app.core.config import settings
from app.models.models import Book

BACKEND_DIR = Path(__file__).resolve().parent.parent

# Real minimal 1x1 images (valid files, not just magic bytes).
JPEG_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////"
    "2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB"
    "/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/xAAUAQEAAAAAAAAAAAAAAAAAAAAA"
    "/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AvwH/2Q=="
)
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="
)
WEBP_BYTES = base64.b64decode("UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoBAAEAAwA0JaQAA3AA/vuUAAA=")
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

COVER_URL_RE = re.compile(
    r"^/media/covers/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(jpg|png|webp)$"
)


@pytest.fixture()
def upload_dir(tmp_path, monkeypatch):
    """Point uploads at a throwaway directory for this test."""
    directory = tmp_path / "uploads"
    monkeypatch.setattr(settings, "upload_dir", str(directory))
    return directory


@pytest.fixture()
def book_id(db_session):
    return db_session.scalar(select(Book).order_by(Book.id)).id


def register_and_login(client, email, password="reader-pass-123", full_name="Demo Reader"):
    response = client.post("/api/v1/auth/register",
                           json={"email": email, "password": password, "full_name": full_name})
    assert response.status_code == 201, response.text
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def upload_cover(client, headers, book_id, filename="cover.jpg",
                 content=JPEG_BYTES, content_type="image/jpeg"):
    return client.post(f"/api/v1/books/{book_id}/cover", headers=headers,
                       files={"file": (filename, content, content_type)})


def upload_printing(client, headers, filename="essay.pdf", content=PDF_BYTES,
                    content_type="application/pdf", **form):
    form.setdefault("pages", "3")
    return client.post("/api/v1/printing/upload", headers=headers, data=form,
                       files={"file": (filename, content, content_type)})


# --- Book covers -----------------------------------------------------------

def test_cover_upload_happy_path_and_media_serving(client, admin_headers, book_id, upload_dir):
    response = upload_cover(client, admin_headers, book_id)
    assert response.status_code == 200, response.text
    cover_url = response.json()["cover_url"]
    assert COVER_URL_RE.match(cover_url), cover_url
    assert cover_url.endswith(".jpg")

    stored = upload_dir / "covers" / cover_url.rsplit("/", 1)[1]
    assert stored.read_bytes() == JPEG_BYTES

    # Public read-only serving with safe headers (no auth needed).
    served = client.get(cover_url)
    assert served.status_code == 200
    assert served.content == JPEG_BYTES
    assert served.headers["content-type"] == "image/jpeg"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "max-age=" in served.headers["cache-control"]

    # The book now reports the same cover_url.
    book = client.get(f"/api/v1/books/{book_id}", headers=admin_headers)
    assert book.json()["cover_url"] == cover_url


@pytest.mark.parametrize("filename,content,content_type", [
    ("cover.png", PNG_BYTES, "image/png"),
    ("cover.webp", WEBP_BYTES, "image/webp"),
    ("cover.jpeg", JPEG_BYTES, "image/jpeg"),
])
def test_cover_upload_accepts_png_webp_jpeg(client, admin_headers, book_id, upload_dir,
                                            filename, content, content_type):
    response = upload_cover(client, admin_headers, book_id, filename, content, content_type)
    assert response.status_code == 200, response.text
    assert COVER_URL_RE.match(response.json()["cover_url"])
    assert client.get(response.json()["cover_url"]).headers["content-type"] == content_type


def test_cover_upload_requires_admin(client, user_headers, book_id, upload_dir):
    assert upload_cover(client, user_headers, book_id).status_code == 403
    assert client.post(f"/api/v1/books/{book_id}/cover",
                       files={"file": ("c.jpg", JPEG_BYTES, "image/jpeg")}).status_code == 401
    assert client.delete(f"/api/v1/books/{book_id}/cover", headers=user_headers).status_code == 403
    assert not (upload_dir / "covers").exists() or not list((upload_dir / "covers").iterdir())


@pytest.mark.parametrize("filename,content,content_type", [
    ("cover.txt", b"hello", "text/plain"),                                   # wrong type entirely
    ("cover.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml"),  # SVG/scriptable
    ("cover.html", b"<html><script>alert(1)</script></html>", "text/html"),  # HTML
    ("cover.png", b"MZ\x90\x00\x03\x00\x00\x00", "image/png"),               # executable disguised
    ("cover.jpg", PNG_BYTES, "image/jpeg"),                                  # magic != extension/type
    ("cover.png", JPEG_BYTES, "image/jpeg"),                                 # extension != declared type
    ("cover.jpg", JPEG_BYTES, "application/octet-stream"),                   # undeclared type
    ("cover.jpg", b"", "image/jpeg"),                                        # empty file
    ("cover", JPEG_BYTES, "image/jpeg"),                                     # no extension
])
def test_cover_upload_rejects_bad_files(client, admin_headers, book_id, upload_dir,
                                        filename, content, content_type):
    response = upload_cover(client, admin_headers, book_id, filename, content, content_type)
    assert response.status_code in (400, 415), response.text
    covers = upload_dir / "covers"
    assert not covers.exists() or not list(covers.iterdir())


def test_cover_upload_oversize_rejected(client, admin_headers, book_id, upload_dir, monkeypatch):
    monkeypatch.setattr(settings, "max_cover_upload_bytes", 100)
    response = upload_cover(client, admin_headers, book_id)
    assert response.status_code == 413, response.text
    covers = upload_dir / "covers"
    assert not covers.exists() or not list(covers.iterdir())


def test_cover_upload_missing_book_404(client, admin_headers, upload_dir):
    assert upload_cover(client, admin_headers, 999999).status_code == 404


def test_cover_replace_and_delete_clean_up_files(client, admin_headers, book_id, upload_dir):
    first = upload_cover(client, admin_headers, book_id).json()["cover_url"]
    first_path = upload_dir / "covers" / first.rsplit("/", 1)[1]
    assert first_path.exists()

    second = upload_cover(client, admin_headers, book_id,
                          "new.png", PNG_BYTES, "image/png").json()["cover_url"]
    assert second != first and second.endswith(".png")
    assert not first_path.exists(), "replacing a cover must delete the old file"
    assert client.get(first).status_code == 404

    deleted = client.delete(f"/api/v1/books/{book_id}/cover", headers=admin_headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["cover_url"] is None
    assert not (upload_dir / "covers" / second.rsplit("/", 1)[1]).exists()
    assert client.get(second).status_code == 404

    # Deleting again (no cover) is a harmless no-op.
    again = client.delete(f"/api/v1/books/{book_id}/cover", headers=admin_headers)
    assert again.status_code == 200 and again.json()["cover_url"] is None


def test_cover_delete_with_external_url(client, admin_headers, book_id, upload_dir):
    external = "https://covers.openlibrary.org/b/isbn/9780451524935-L.jpg?default=false"
    updated = client.put(f"/api/v1/books/{book_id}", headers=admin_headers,
                         json={"cover_url": external})
    assert updated.status_code == 200, updated.text
    deleted = client.delete(f"/api/v1/books/{book_id}/cover", headers=admin_headers)
    assert deleted.status_code == 200 and deleted.json()["cover_url"] is None


def test_book_delete_removes_cover_file(client, admin_headers, upload_dir):
    created = client.post("/api/v1/books", headers=admin_headers,
                          json={"title": "Ephemeral", "author": "Anon", "total_copies": 1})
    assert created.status_code == 201, created.text
    new_id = created.json()["id"]
    cover_url = upload_cover(client, admin_headers, new_id).json()["cover_url"]
    stored = upload_dir / "covers" / cover_url.rsplit("/", 1)[1]
    assert stored.exists()
    assert client.delete(f"/api/v1/books/{new_id}", headers=admin_headers).status_code == 200
    assert not stored.exists()


@pytest.mark.parametrize("path", [
    "/media/covers/not-a-uuid.jpg",
    "/media/covers/123e4567-e89b-12d3-a456-426614174000.pdf",
    "/media/covers/123E4567-E89B-12D3-A456-426614174000.jpg",
    "/media/covers/123e4567-e89b-12d3-a456-426614174000.jpg/extra",
    "/media/covers/..%2f..%2fapp%2fmain.py",
    "/media/covers/%2e%2e%2fprinting",
    "/media/covers/",
    "/media/",
])
def test_media_serving_rejects_unsafe_paths(client, upload_dir, path):
    assert client.get(path).status_code == 404


# --- Printing uploads --------------------------------------------------------

def test_printing_upload_happy_path_and_metadata(client, user_headers, upload_dir):
    response = upload_printing(client, user_headers, filename="../../My Essay.pdf", copies="2")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["document_name"] == "My Essay.pdf"      # sanitised default
    assert body["file_name"] == "My Essay.pdf"
    assert body["file_content_type"] == "application/pdf"
    assert body["file_size"] == len(PDF_BYTES)
    assert body["has_file"] is True
    assert body["pages"] == 3 and body["copies"] == 2 and body["status"] == "pending"
    assert "file_stored_name" not in body               # never exposed

    stored = list((upload_dir / "printing").iterdir())
    assert len(stored) == 1 and stored[0].read_bytes() == PDF_BYTES
    assert re.match(r"^[0-9a-f-]{36}\.pdf$", stored[0].name)

    mine = client.get("/api/v1/printing/me", headers=user_headers)
    assert mine.status_code == 200
    assert mine.json()[0]["has_file"] is True
    assert mine.json()[0]["file_name"] == "My Essay.pdf"
    assert mine.json()[0]["file_size"] == len(PDF_BYTES)


def test_printing_upload_explicit_document_name_and_image(client, user_headers, upload_dir):
    response = upload_printing(client, user_headers, filename="scan.png", content=PNG_BYTES,
                               content_type="image/png", pages="1",
                               document_name="Chapter 4 scan")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["document_name"] == "Chapter 4 scan"
    assert body["file_name"] == "scan.png"
    assert body["file_content_type"] == "image/png"
    assert body["copies"] == 1  # default


def test_printing_json_endpoint_still_works(client, user_headers, upload_dir):
    created = client.post("/api/v1/printing", headers=user_headers,
                          json={"document_name": "essay.pdf", "pages": 10, "copies": 2})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["has_file"] is False
    assert body["file_name"] is None and body["file_content_type"] is None
    assert body["file_size"] is None
    # No file attached -> download is 404, even for the owner.
    download = client.get(f"/api/v1/printing/{body['id']}/file", headers=user_headers)
    assert download.status_code == 404


@pytest.mark.parametrize("filename,content,content_type", [
    ("essay.docx", b"PK\x03\x04" + b"\x00" * 100,
     "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("essay.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100, "application/msword"),
    ("essay.pdf", PNG_BYTES, "application/pdf"),       # magic mismatch
    ("essay.html", b"<html>hi</html>", "text/html"),
    ("essay.pdf", b"", "application/pdf"),             # empty
])
def test_printing_upload_rejects_bad_files(client, user_headers, upload_dir,
                                           filename, content, content_type):
    response = upload_printing(client, user_headers, filename, content, content_type)
    assert response.status_code in (400, 415), response.text
    printing = upload_dir / "printing"
    assert not printing.exists() or not list(printing.iterdir())


def test_printing_upload_oversize_and_validation(client, user_headers, upload_dir, monkeypatch):
    monkeypatch.setattr(settings, "max_print_upload_bytes", 10)
    assert upload_printing(client, user_headers).status_code == 413

    monkeypatch.setattr(settings, "max_print_upload_bytes", 20 * 1024 * 1024)
    # pages is required and bounded; copies is bounded.
    missing_pages = client.post("/api/v1/printing/upload", headers=user_headers,
                                files={"file": ("e.pdf", PDF_BYTES, "application/pdf")})
    assert missing_pages.status_code == 422
    assert upload_printing(client, user_headers, pages="0").status_code == 422
    assert upload_printing(client, user_headers, copies="0").status_code == 422
    # Unauthenticated upload is refused.
    assert client.post("/api/v1/printing/upload", data={"pages": "1"},
                       files={"file": ("e.pdf", PDF_BYTES, "application/pdf")}).status_code == 401


def test_printing_download_authorisation(client, user_headers, admin_headers, upload_dir):
    created = upload_printing(client, user_headers, filename='my "essay".pdf')
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    # Owner: exact bytes, attachment disposition, safe headers.
    download = client.get(f"/api/v1/printing/{request_id}/file", headers=user_headers)
    assert download.status_code == 200
    assert download.content == PDF_BYTES
    assert download.headers["content-type"] == "application/pdf"
    disposition = download.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert "essay" in disposition and '"' not in disposition.split("filename=")[-1].strip('"')
    assert download.headers["x-content-type-options"] == "nosniff"

    # Another user: 403. Admin: allowed. Missing id: 404. No auth: 401.
    other_headers = register_and_login(client, "other@example.com")
    assert client.get(f"/api/v1/printing/{request_id}/file", headers=other_headers).status_code == 403
    assert client.get(f"/api/v1/printing/{request_id}/file", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/printing/999999/file", headers=user_headers).status_code == 404
    assert client.get(f"/api/v1/printing/{request_id}/file").status_code == 401


# --- Migration 0003 ------------------------------------------------------------

def _alembic_config(database_url):
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def _printing_columns(url):
    engine = create_engine(url)
    columns = {c["name"] for c in inspect(engine).get_columns("printing_requests")}
    engine.dispose()
    return columns


def test_migration_0003_upgrade_from_0002_and_downgrade(tmp_path):
    url = f"sqlite:///{tmp_path}/staged.db"
    config = _alembic_config(url)
    new_columns = {"file_stored_name", "file_name", "file_content_type", "file_size"}

    command.upgrade(config, "0002_auth_tokens")
    assert not (new_columns & _printing_columns(url))

    # A pre-Phase-3 printing row must survive the upgrade with NULLs.
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (email, full_name, hashed_password, role, created_at) "
            "VALUES ('a@example.com', 'A', 'x', 'user', '2026-12-15 00:00:00')"))
        conn.execute(text(
            "INSERT INTO printing_requests (user_id, document_name, pages, copies, status, created_at) "
            "VALUES (1, 'old.pdf', 2, 1, 'pending', '2026-12-15 00:00:00')"))
    engine.dispose()

    command.upgrade(config, "head")
    assert new_columns <= _printing_columns(url)
    engine = create_engine(url)
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT document_name, file_stored_name, file_name, file_size "
            "FROM printing_requests")).one()
    engine.dispose()
    assert row == ("old.pdf", None, None, None)

    command.downgrade(config, "0002_auth_tokens")
    assert not (new_columns & _printing_columns(url))

    command.upgrade(config, "head")
    assert new_columns <= _printing_columns(url)


def test_migration_fresh_head_has_printing_file_columns(tmp_path):
    url = f"sqlite:///{tmp_path}/fresh.db"
    command.upgrade(_alembic_config(url), "head")
    assert {"file_stored_name", "file_name", "file_content_type", "file_size"} \
        <= _printing_columns(url)
