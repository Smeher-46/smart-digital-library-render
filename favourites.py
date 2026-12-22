"""Favourite books for the current user."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.models import Book, Favourite, User
from app.schemas.schemas import BookOut

router = APIRouter(prefix="/favourites", tags=["favourites"])


@router.get("", response_model=list[BookOut])
def list_favourites(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> list[Book]:
    return list(db.scalars(
        select(Book).join(Favourite, Favourite.book_id == Book.id)
        .where(Favourite.user_id == current_user.id).order_by(Book.title)))


@router.post("/{book_id}", response_model=BookOut, status_code=status.HTTP_201_CREATED)
def add_favourite(book_id: int, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user)) -> Book:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    existing = db.scalar(select(Favourite).where(Favourite.user_id == current_user.id, Favourite.book_id == book_id))
    if existing is None:
        db.add(Favourite(user_id=current_user.id, book_id=book_id))
        db.commit()
    return book


@router.delete("/{book_id}")
def remove_favourite(book_id: int, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)) -> dict:
    favourite = db.scalar(select(Favourite).where(Favourite.user_id == current_user.id,
                                                  Favourite.book_id == book_id))
    if favourite is None:
        raise HTTPException(status_code=404, detail="Favourite not found")
    db.delete(favourite)
    db.commit()
    return {"detail": "Favourite removed"}
