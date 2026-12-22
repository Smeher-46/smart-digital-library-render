"""Smart Digital Library API — FastAPI application entry point.

Run locally:  uvicorn app.main:app --reload --port 8000
Interactive docs: http://localhost:8000/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import admin, auth, books, borrowings, catalogue, favourites, media, notifications, printing
from app.core.config import settings
from app.db.base import Base
from app.db.session import engine
import app.models  # noqa: F401  (registers all tables)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Development convenience so the API runs without migrations; it only
    # creates missing tables and never alters existing ones. The production
    # path is Alembic (`alembic upgrade head`) — see README.md. Existing
    # auto-created databases should be stamped, not upgraded from scratch.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title=settings.app_name, version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Host-header allow-list, only when TRUSTED_HOSTS is configured (the
# production reverse-proxy deployment). Unset = disabled, so local
# development, the emulator and tests behave exactly as before.
if settings.trusted_host_list:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_host_list)

for router in (auth.router, books.router, borrowings.router, favourites.router,
               catalogue.router, printing.router, notifications.router, admin.router):
    app.include_router(router, prefix="/api/v1")

# Public read-only book covers: GET /media/covers/<uuid>.<ext>
app.include_router(media.router)


@app.get("/health", tags=["health"])
def health() -> dict:
    return {"status": "ok"}
