"""Importing this package registers all tables on Base.metadata (Alembic-ready)."""
from app.db.base import Base
from app.models.models import (  # noqa: F401
    Book, Borrowing, Bundle, Category, Favourite, Notification,
    OnlineResource, PasswordResetToken, PrintingRequest, RefreshToken,
    Thing, User, bundle_books,
)

__all__ = ["Base", "Book", "Borrowing", "Bundle", "Category", "Favourite",
           "Notification", "OnlineResource", "PasswordResetToken",
           "PrintingRequest", "RefreshToken", "Thing", "User", "bundle_books"]
