"""Public, read-only serving of uploaded book covers (Phase 3).

Mounted at /media (outside /api/v1) so ``BookOut.cover_url`` values of
the form ``/media/covers/<uuid>.<ext>`` resolve directly against the
API origin. Only files this server stored (strict UUID names, image
extensions) are served; there is no directory listing and no way to
address anything outside the covers directory. Printing documents are
never served here — they require the authenticated download endpoint.
"""
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.services.uploads import COVER_CONTENT_TYPES, covers_dir, resolve_stored_path

router = APIRouter(prefix="/media", tags=["media"])


@router.get("/covers/{filename}")
def get_cover(filename: str) -> FileResponse:
    path = resolve_stored_path(covers_dir(), filename, set(COVER_CONTENT_TYPES))
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Cover not found")
    extension = filename.rsplit(".", 1)[1]
    return FileResponse(
        path,
        media_type=COVER_CONTENT_TYPES[extension],
        headers={
            # The stored bytes were validated as this image type on
            # upload; nosniff + a sandbox CSP stop a browser from ever
            # interpreting them as HTML/script.
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            # UUID names are unique per upload, so covers are immutable
            # and safe to cache aggressively.
            "Cache-Control": "public, max-age=31536000, immutable",
        },
    )
