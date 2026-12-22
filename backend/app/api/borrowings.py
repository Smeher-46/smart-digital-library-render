"""Borrowing and return endpoints; availability is adjusted transactionally."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.models import Book, Borrowing, User
from app.schemas.schemas import BorrowingCreate, BorrowingOut

router = APIRouter(prefix="/borrowings", tags=["borrowings"])


@router.post("", response_model=BorrowingOut, status_code=status.HTTP_201_CREATED)
def borrow_book(payload: BorrowingCreate, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)) -> Borrowing:
    book = db.get(Book, payload.book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    if book.available_copies <= 0:
        raise HTTPException(status_code=400, detail="No copies available")
    if db.scalar(select(Borrowing).where(Borrowing.user_id == current_user.id,
                                         Borrowing.book_id == book.id, Borrowing.status == "active")):
        raise HTTPException(status_code=400, detail="You already have this book on loan")
    now = datetime.now(timezone.utc)
    borrowing = Borrowing(book_id=book.id, user_id=current_user.id, borrowed_at=now,
                          due_at=now + timedelta(days=settings.loan_period_days), status="active")
    book.available_copies -= 1
    db.add(borrowing)
    db.commit()
    db.refresh(borrowing)
    return borrowing


@router.post("/{borrowing_id}/return", response_model=BorrowingOut)
def return_book(borrowing_id: int, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)) -> Borrowing:
    borrowing = db.get(Borrowing, borrowing_id)
    if borrowing is None or (borrowing.user_id != current_user.id and current_user.role != "admin"):
        raise HTTPException(status_code=404, detail="Borrowing not found")
    if borrowing.status == "returned":
        raise HTTPException(status_code=400, detail="Book already returned")
    borrowing.status = "returned"
    borrowing.returned_at = datetime.now(timezone.utc)
    book = db.get(Book, borrowing.book_id)
    if book is not None:
        book.available_copies = min(book.total_copies, book.available_copies + 1)
    db.commit()
    db.refresh(borrowing)
    return borrowing


@router.get("/me", response_model=list[BorrowingOut])
def my_borrowings(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> list[Borrowing]:
    """All of the current user's borrowings, newest first (active and returned)."""
    return list(db.scalars(select(Borrowing).where(Borrowing.user_id == current_user.id)
                           .order_by(Borrowing.borrowed_at.desc())))


@router.get("/history", response_model=list[BorrowingOut])
def borrowing_history(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> list[Borrowing]:
    """Same list as /me: the full history including returned items, newest first."""
    return my_borrowings(db=db, current_user=current_user)
