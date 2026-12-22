"""Admin-only endpoints: user list and library statistics."""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.models import models as m
from app.schemas.schemas import AdminStats, UserOut

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: m.User = Depends(require_admin)) -> list[m.User]:
    return list(db.scalars(select(m.User).order_by(m.User.id)))


@router.get("/stats", response_model=AdminStats)
def stats(db: Session = Depends(get_db), _: m.User = Depends(require_admin)) -> AdminStats:
    def count(model) -> int:
        return db.scalar(select(func.count()).select_from(model)) or 0

    return AdminStats(
        users=count(m.User), books=count(m.Book), categories=count(m.Category),
        borrowings=count(m.Borrowing),
        active_borrowings=db.scalar(select(func.count()).select_from(m.Borrowing)
                                    .where(m.Borrowing.status == "active")) or 0,
        favourites=count(m.Favourite), printing_requests=count(m.PrintingRequest),
        resources=count(m.OnlineResource), bundles=count(m.Bundle), things=count(m.Thing),
    )
