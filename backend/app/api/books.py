"""Book catalogue and category endpoints."""
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.core.config import settings
from app.db.session import get_db
from app.models.models import Book, Borrowing, Category, User
from app.schemas.schemas import BookCreate, BookOut, BookUpdate, CategoryCreate, CategoryOut
from app.services.uploads import (
    COVER_KINDS,
    COVER_URL_PREFIX,
    covers_dir,
    delete_cover_file,
    delete_stored_file,
    store_upload,
)

router = APIRouter(tags=["books"])


def _validate_book_refs(db: Session, category_id: int | None, isbn: str | None, exclude_id: int | None = None) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise HTTPException(status_code=400, detail="Category not found")
    if isbn:
        query = select(Book).where(Book.isbn == isbn)
        if exclude_id is not None:
            query = query.where(Book.id != exclude_id)
        if db.scalar(query):
            raise HTTPException(status_code=400, detail="A book with this ISBN already exists")


@router.get("/books", response_model=list[BookOut])
def list_books(
    search: str | None = None,
    category_id: int | None = None,
    available_only: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Book]:
    query = select(Book)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.where(or_(Book.title.ilike(pattern), Book.author.ilike(pattern), Book.isbn.ilike(pattern)))
    if category_id is not None:
        query = query.where(Book.category_id == category_id)
    if available_only:
        query = query.where(Book.available_copies > 0)
    return list(db.scalars(query.order_by(Book.title).limit(limit).offset(offset)))


# Defined before /books/{book_id} so "isbn" is never parsed as an id.
@router.get("/books/isbn/{isbn}", response_model=BookOut)
def get_book_by_isbn(isbn: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> Book:
    book = db.scalar(select(Book).where(Book.isbn == isbn))
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return book


@router.get("/books/{book_id}", response_model=BookOut)
def get_book(book_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> Book:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return book


@router.post("/books", response_model=BookOut, status_code=status.HTTP_201_CREATED)
def create_book(payload: BookCreate, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> Book:
    _validate_book_refs(db, payload.category_id, payload.isbn)
    data = payload.model_dump()
    if data["available_copies"] is None:
        data["available_copies"] = data["total_copies"]
    if data["available_copies"] > data["total_copies"]:
        raise HTTPException(status_code=400, detail="available_copies cannot exceed total_copies")
    book = Book(**data)
    db.add(book)
    db.commit()
    db.refresh(book)
    return book


@router.put("/books/{book_id}", response_model=BookOut)
def update_book(book_id: int, payload: BookUpdate, db: Session = Depends(get_db),
                _: User = Depends(require_admin)) -> Book:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    data = payload.model_dump(exclude_unset=True)
    _validate_book_refs(db, data.get("category_id"), data.get("isbn"), exclude_id=book_id)
    # Keep availability sensible when only the total changes.
    if "total_copies" in data and "available_copies" not in data:
        delta = data["total_copies"] - book.total_copies
        data["available_copies"] = max(0, min(data["total_copies"], book.available_copies + delta))
    old_cover_url = book.cover_url
    for field, value in data.items():
        setattr(book, field, value)
    if book.available_copies > book.total_copies:
        db.rollback()
        raise HTTPException(status_code=400, detail="available_copies cannot exceed total_copies")
    db.commit()
    db.refresh(book)
    # If the cover was replaced/cleared through a plain update, do not
    # orphan the previously uploaded local file (external URLs are
    # ignored by delete_cover_file).
    if book.cover_url != old_cover_url:
        delete_cover_file(old_cover_url)
    return book


@router.delete("/books/{book_id}")
def delete_book(book_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    if db.scalar(select(Borrowing).where(Borrowing.book_id == book_id, Borrowing.status == "active")):
        raise HTTPException(status_code=400, detail="Book has active borrowings and cannot be deleted")
    cover_url = book.cover_url
    db.delete(book)
    db.commit()
    # Remove the uploaded cover file (if any) so deletions do not
    # orphan files under UPLOAD_DIR/covers/.
    delete_cover_file(cover_url)
    return {"detail": "Book deleted"}


@router.post("/books/{book_id}/cover", response_model=BookOut)
async def upload_book_cover(book_id: int, file: UploadFile = File(...),
                            db: Session = Depends(get_db),
                            _: User = Depends(require_admin)) -> Book:
    """Upload/replace a book cover (admin only, multipart field ``file``).

    JPEG/PNG/WebP only, validated by extension + declared content type
    + magic bytes; stored under a UUID name and served from
    ``/media/covers/<uuid>.<ext>``. Replacing a cover deletes the old
    local file.
    """
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    stored = await store_upload(
        file,
        directory=covers_dir(),
        allowed_kinds=COVER_KINDS,
        max_bytes=settings.max_cover_upload_bytes,
        label="cover",
    )
    old_cover_url = book.cover_url
    book.cover_url = f"{COVER_URL_PREFIX}{stored.stored_name}"
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_stored_file(covers_dir(), stored.stored_name, {"jpg", "png", "webp"})
        raise
    db.refresh(book)
    if old_cover_url != book.cover_url:
        delete_cover_file(old_cover_url)
    return book


@router.delete("/books/{book_id}/cover", response_model=BookOut)
def delete_book_cover(book_id: int, db: Session = Depends(get_db),
                      _: User = Depends(require_admin)) -> Book:
    """Remove a book's cover (admin only); deletes the local file if any."""
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    old_cover_url = book.cover_url
    book.cover_url = None
    db.commit()
    db.refresh(book)
    delete_cover_file(old_cover_url)
    return book


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)))


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(payload: CategoryCreate, db: Session = Depends(get_db),
                    _: User = Depends(require_admin)) -> Category:
    if db.scalar(select(Category).where(Category.name == payload.name.strip())):
        raise HTTPException(status_code=400, detail="Category already exists")
    category = Category(name=payload.name.strip(), description=payload.description)
    db.add(category)
    db.commit()
    db.refresh(category)
    return category
