"""Smart Digital Library API — FastAPI application entry point.

Run locally:  uvicorn app.main:app --reload --port 8000
Interactive docs: http://localhost:8000/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, auth, books, borrowings, catalogue, favourites, notifications, printing
from app.core.config import settings
from app.db.base import Base
from app.db.session import engine
import app.models  # noqa: F401  (registers all tables)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Phase 1 convenience so the API runs without migrations. For production,
    # manage schema changes with Alembic (models are importable via app.models).
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (auth.router, books.router, borrowings.router, favourites.router,
               catalogue.router, printing.router, notifications.router, admin.router):
    app.include_router(router, prefix="/api/v1")


@app.get("/health", tags=["health"])
def health() -> dict:
    return {"status": "ok"}
