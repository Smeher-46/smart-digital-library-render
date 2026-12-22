"""Phase 3 upload handling: book covers and printing documents.

Security model
--------------
* Only an explicit allow-list of file kinds is accepted, and three
  independent signals must all agree on the same kind: the filename
  extension, the client-declared Content-Type, and the file's magic
  bytes. Anything else (SVG/HTML, executables, scripts, DOC/DOCX,
  mismatched declarations) is rejected with 415 before it is stored.
* Files are streamed to disk in chunks with a hard size cap, so an
  oversize upload is aborted (413) without being held in memory; the
  partial file is removed.
* Stored names are server-generated UUIDs with a canonical extension.
  The client-supplied filename is never used as a filesystem path; a
  sanitised copy is kept only as display/download metadata.
* Everything lives under ``settings.upload_dir`` in ``covers/`` and
  ``printing/`` subdirectories. Paths handed back to the filesystem are
  re-validated against a strict UUID filename pattern and resolved
  inside their directory, so traversal outside the upload tree is not
  possible through cover URLs or stored printing metadata.

DOC/DOCX are deliberately not accepted for printing: DOCX is a ZIP
container (validating it properly means inspecting archive members,
with zip-bomb and macro risks) and DOC is a legacy OLE compound file.
PDF and images can be verified reliably from magic bytes, so those
are the supported printing formats. Users can export Word documents
to PDF before uploading.
"""
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

# backend/ directory (this file is backend/app/services/uploads.py).
BACKEND_DIR = Path(__file__).resolve().parents[2]

_CHUNK_SIZE = 64 * 1024
# Enough bytes to check every supported signature (WebP needs 12).
_MAGIC_READ_SIZE = 512


@dataclass(frozen=True)
class FileKind:
    """One accepted file kind and how to recognise it."""

    name: str                      # "jpeg" | "png" | "webp" | "pdf"
    canonical_extension: str       # extension used for the stored name
    extensions: frozenset          # accepted client extensions (no dot)
    content_type: str              # the one accepted declared type


JPEG = FileKind("jpeg", "jpg", frozenset({"jpg", "jpeg"}), "image/jpeg")
PNG = FileKind("png", "png", frozenset({"png"}), "image/png")
WEBP = FileKind("webp", "webp", frozenset({"webp"}), "image/webp")
PDF = FileKind("pdf", "pdf", frozenset({"pdf"}), "application/pdf")

COVER_KINDS = (JPEG, PNG, WEBP)
PRINTING_KINDS = (PDF, JPEG, PNG, WEBP)

COVER_CONTENT_TYPES = {kind.canonical_extension: kind.content_type for kind in COVER_KINDS}
PRINTING_CONTENT_TYPES = {kind.canonical_extension: kind.content_type for kind in PRINTING_KINDS}

# Stored files are always "<uuid4>.<canonical extension>".
_STORED_NAME_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.([a-z0-9]+)$"
)
COVER_URL_PREFIX = "/media/covers/"


def _detect_kind(header: bytes) -> FileKind | None:
    """Identify a file kind from its leading bytes, or None."""
    if header.startswith(b"\xff\xd8\xff"):
        return JPEG
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return WEBP
    if header.startswith(b"%PDF-"):
        return PDF
    return None


def _extension_of(filename: str | None) -> str:
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].strip().lower()


def _declared_content_type(upload: UploadFile) -> str:
    # Drop any parameters ("image/jpeg; charset=...") and normalise case.
    return (upload.content_type or "").split(";")[0].strip().lower()


def sanitise_filename(filename: str | None, fallback: str = "document") -> str:
    """Return a display-safe version of a client-supplied filename.

    Strips any directory components (both / and \\), control characters,
    quotes and other header-unsafe characters, and leading dots, and
    caps the length. The result is only ever used as metadata and in a
    Content-Disposition header — never as a filesystem path.
    """
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    cleaned = "".join(
        ch for ch in name
        if ch.isprintable() and ch not in '<>:"/\\|?*\r\n'
    ).strip().strip(".").strip()
    if not cleaned:
        return fallback
    if len(cleaned) > 200:
        stem, dot, ext = cleaned.rpartition(".")
        cleaned = (stem[:190] + dot + ext[:9]) if dot and len(ext) <= 10 else cleaned[:200]
    return cleaned


def upload_root() -> Path:
    """Resolved upload directory (relative paths anchor at backend/)."""
    root = Path(settings.upload_dir).expanduser()
    if not root.is_absolute():
        root = BACKEND_DIR / root
    return root.resolve()


def covers_dir() -> Path:
    return upload_root() / "covers"


def printing_dir() -> Path:
    return upload_root() / "printing"


@dataclass
class StoredUpload:
    stored_name: str        # "<uuid>.<ext>" — the only on-disk name
    kind: FileKind
    size: int
    original_name: str      # sanitised client filename (metadata only)

    @property
    def content_type(self) -> str:
        return self.kind.content_type


async def store_upload(
    upload: UploadFile,
    *,
    directory: Path,
    allowed_kinds: tuple[FileKind, ...],
    max_bytes: int,
    label: str,
) -> StoredUpload:
    """Validate and stream an upload into ``directory`` under a UUID name.

    Raises HTTPException 415 (unsupported/mismatched type), 413
    (oversize) or 400 (empty file). On any failure no file is left
    behind.
    """
    extension = _extension_of(upload.filename)
    declared = _declared_content_type(upload)
    by_extension = next((k for k in allowed_kinds if extension in k.extensions), None)
    by_declared = next((k for k in allowed_kinds if declared == k.content_type), None)
    allowed_desc = ", ".join(sorted(k.name.upper() for k in allowed_kinds))
    if by_extension is None or by_declared is None or by_extension is not by_declared:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported {label} file type; allowed: {allowed_desc}. "
                   "The filename extension and Content-Type must match the file.",
        )
    kind = by_extension

    directory.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4()}.{kind.canonical_extension}"
    final_path = directory / stored_name
    temp_path = directory / f".upload-{uuid.uuid4()}.tmp"

    size = 0
    header = b""
    try:
        with open(temp_path, "wb") as out:
            while True:
                chunk = await upload.read(_CHUNK_SIZE)
                if not chunk:
                    break
                if len(header) < _MAGIC_READ_SIZE:
                    header += chunk[: _MAGIC_READ_SIZE - len(header)]
                    if len(header) >= 12:
                        # Enough bytes to judge every signature (WebP
                        # needs 12); fail fast before writing more of a
                        # bogus file. Smaller files are checked at EOF.
                        if _detect_kind(header) is not kind:
                            raise HTTPException(
                                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                                detail=f"File contents do not match the declared "
                                       f"{kind.name.upper()} type.",
                            )
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"{label.capitalize()} file exceeds the "
                               f"{max_bytes // (1024 * 1024)} MiB size limit.",
                    )
                out.write(chunk)
        if size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty.",
            )
        # Final magic-byte check covers very small files too.
        if _detect_kind(header) is not kind:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"File contents do not match the declared {kind.name.upper()} type.",
            )
        os.replace(temp_path, final_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()

    return StoredUpload(
        stored_name=stored_name,
        kind=kind,
        size=size,
        original_name=sanitise_filename(upload.filename, fallback=f"document.{kind.canonical_extension}"),
    )


def resolve_stored_path(directory: Path, stored_name: str | None,
                        allowed_extensions: set[str]) -> Path | None:
    """Resolve a stored filename inside ``directory``, or None if unsafe.

    The name must match the strict UUID pattern with an allowed
    extension, and the resolved path must sit directly inside the
    directory (defends against symlinks/traversal in stored metadata).
    """
    if not stored_name:
        return None
    match = _STORED_NAME_RE.match(stored_name)
    if match is None or match.group(1) not in allowed_extensions:
        return None
    directory_resolved = directory.resolve()
    path = (directory_resolved / stored_name).resolve()
    if path.parent != directory_resolved:
        return None
    return path


def delete_stored_file(directory: Path, stored_name: str | None,
                       allowed_extensions: set[str]) -> None:
    """Best-effort removal of one of our stored files; never raises."""
    path = resolve_stored_path(directory, stored_name, allowed_extensions)
    if path is not None:
        path.unlink(missing_ok=True)


def cover_stored_name_from_url(cover_url: str | None) -> str | None:
    """Extract the stored filename iff ``cover_url`` is one of ours.

    External URLs (e.g. seeded Open Library covers) return None so they
    are never treated as local files.
    """
    if cover_url and cover_url.startswith(COVER_URL_PREFIX):
        name = cover_url[len(COVER_URL_PREFIX):]
        if _STORED_NAME_RE.match(name):
            return name
    return None


def delete_cover_file(cover_url: str | None) -> None:
    """Remove the local file behind a cover_url, if it is one of ours."""
    delete_stored_file(covers_dir(), cover_stored_name_from_url(cover_url),
                       set(COVER_CONTENT_TYPES))
