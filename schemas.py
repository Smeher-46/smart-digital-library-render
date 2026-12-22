"""Pydantic request/response schemas — these define the shared API contract."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth / users ---
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(ORMModel):
    id: int
    email: EmailStr
    full_name: str
    role: str


# --- Books / categories ---
class BookCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    author: str = Field(min_length=1, max_length=200)
    isbn: str | None = Field(default=None, max_length=20)
    description: str | None = None
    category_id: int | None = None
    cover_url: str | None = Field(default=None, max_length=1000)
    published_year: int | None = Field(default=None, ge=0, le=2100)
    total_copies: int = Field(default=1, ge=0)
    available_copies: int | None = Field(default=None, ge=0)


class BookUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    author: str | None = Field(default=None, min_length=1, max_length=200)
    isbn: str | None = Field(default=None, max_length=20)
    description: str | None = None
    category_id: int | None = None
    cover_url: str | None = Field(default=None, max_length=1000)
    published_year: int | None = Field(default=None, ge=0, le=2100)
    total_copies: int | None = Field(default=None, ge=0)
    available_copies: int | None = Field(default=None, ge=0)


class BookOut(ORMModel):
    id: int
    title: str
    author: str
    isbn: str | None
    description: str | None
    category_id: int | None
    cover_url: str | None
    published_year: int | None
    total_copies: int
    available_copies: int


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None


class CategoryOut(ORMModel):
    id: int
    name: str
    description: str | None


# --- Borrowings ---
class BorrowingCreate(BaseModel):
    book_id: int


class BorrowingOut(ORMModel):
    id: int
    book_id: int
    user_id: int
    borrowed_at: datetime
    due_at: datetime
    returned_at: datetime | None
    status: str


# --- Catalogue extras ---
class ResourceOut(ORMModel):
    id: int
    title: str
    description: str | None
    url: str
    type: str


class BundleOut(ORMModel):
    id: int
    title: str
    description: str | None
    book_ids: list[int]


class ThingOut(ORMModel):
    id: int
    name: str
    description: str | None
    available: bool


# --- Printing / notifications / admin ---
class PrintingCreate(BaseModel):
    document_name: str = Field(min_length=1, max_length=300)
    pages: int = Field(ge=1, le=10000)
    copies: int = Field(default=1, ge=1, le=100)


class PrintingOut(ORMModel):
    id: int
    user_id: int
    document_name: str
    pages: int
    copies: int
    status: str
    created_at: datetime


class NotificationOut(ORMModel):
    id: int
    title: str
    message: str
    is_read: bool
    created_at: datetime


class AdminStats(BaseModel):
    users: int
    books: int
    categories: int
    borrowings: int
    active_borrowings: int
    favourites: int
    printing_requests: int
    resources: int
    bundles: int
    things: int
