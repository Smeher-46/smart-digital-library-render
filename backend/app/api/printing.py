"""Mobile printing requests.

Phase 1 JSON endpoint (``POST /printing``) is unchanged. Phase 3 adds
``POST /printing/upload`` (multipart document upload: PDF/JPEG/PNG/
WebP \u2014 DOC/DOCX are rejected, see app/services/uploads.py) and an
authenticated ``GET /printing/{id}/file`` download for the owner or an
admin. Uploaded documents are never served inline or publicly.
"""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.models import PrintingRequest, User
from app.schemas.schemas import PrintingCreate, PrintingOut
from app.services.uploads import (
    PRINTING_CONTENT_TYPES,
    PRINTING_KINDS,
    delete_stored_file,
    printing_dir,
    resolve_stored_path,
    sanitise_filename,
    store_upload,
)

router = APIRouter(prefix="/printing", tags=["printing"])


@router.post("", response_model=PrintingOut, status_code=status.HTTP_201_CREATED)
def create_printing_request(payload: PrintingCreate, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)) -> PrintingRequest:
    request = PrintingRequest(user_id=current_user.id, status="pending", **payload.model_dump())
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


@router.post("/upload", response_model=PrintingOut, status_code=status.HTTP_201_CREATED)
async def upload_printing_request(
    file: UploadFile = File(...),
    pages: int = Form(..., ge=1, le=10000),
    copies: int = Form(default=1, ge=1, le=100),
    document_name: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PrintingRequest:
    """Create a printing request with an uploaded document attached."""
    if document_name is not None and len(document_name.strip()) > 300:
        raise HTTPException(status_code=422, detail="document_name must be at most 300 characters")
    stored = await store_upload(
        file,
        directory=printing_dir(),
        allowed_kinds=PRINTING_KINDS,
        max_bytes=settings.max_print_upload_bytes,
        label="printing",
    )
    name = (document_name or "").strip() or stored.original_name
    request = PrintingRequest(
        user_id=current_user.id,
        document_name=name[:300],
        pages=pages,
        copies=copies,
        status="pending",
        file_stored_name=stored.stored_name,
        file_name=stored.original_name,
        file_content_type=stored.content_type,
        file_size=stored.size,
    )
    db.add(request)
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_stored_file(printing_dir(), stored.stored_name, set(PRINTING_CONTENT_TYPES))
        raise
    db.refresh(request)
    return request


@router.get("/me", response_model=list[PrintingOut])
def my_printing_requests(db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)) -> list[PrintingRequest]:
    return list(db.scalars(select(PrintingRequest).where(PrintingRequest.user_id == current_user.id)
                           .order_by(PrintingRequest.created_at.desc())))


@router.get("/{request_id}/file")
def download_printing_file(request_id: int, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)) -> FileResponse:
    """Download the uploaded document (owner or admin only, attachment)."""
    request = db.get(PrintingRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Printing request not found")
    if request.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="You do not have access to this file")
    path = resolve_stored_path(printing_dir(), request.file_stored_name,
                               set(PRINTING_CONTENT_TYPES))
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="No file attached to this printing request")
    # Serve the validated type recorded at upload; anything unexpected
    # in the database falls back to a non-renderable type. The download
    # is always an attachment with a sanitised filename, never inline,
    # so uploaded content cannot be rendered as HTML in our origin.
    content_type = request.file_content_type
    if content_type not in PRINTING_CONTENT_TYPES.values():
        content_type = "application/octet-stream"
    download_name = sanitise_filename(request.file_name, fallback=path.name)
    return FileResponse(
        path,
        media_type=content_type,
        filename=download_name,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )
