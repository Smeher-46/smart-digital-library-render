"""Mobile printing requests."""
from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.models import PrintingRequest, User
from app.schemas.schemas import PrintingCreate, PrintingOut

router = APIRouter(prefix="/printing", tags=["printing"])


@router.post("", response_model=PrintingOut, status_code=status.HTTP_201_CREATED)
def create_printing_request(payload: PrintingCreate, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)) -> PrintingRequest:
    request = PrintingRequest(user_id=current_user.id, status="pending", **payload.model_dump())
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


@router.get("/me", response_model=list[PrintingOut])
def my_printing_requests(db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)) -> list[PrintingRequest]:
    return list(db.scalars(select(PrintingRequest).where(PrintingRequest.user_id == current_user.id)
                           .order_by(PrintingRequest.created_at.desc())))
