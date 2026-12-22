"""Online resources, book bundles, and the Library of Things."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.models import Bundle, OnlineResource, Thing, User
from app.schemas.schemas import BundleOut, ResourceOut, ThingOut

router = APIRouter(tags=["catalogue"])


@router.get("/resources", response_model=list[ResourceOut])
def list_resources(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[OnlineResource]:
    return list(db.scalars(select(OnlineResource).order_by(OnlineResource.title)))


@router.get("/bundles", response_model=list[BundleOut])
def list_bundles(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[Bundle]:
    return list(db.scalars(select(Bundle).options(selectinload(Bundle.books)).order_by(Bundle.title)))


@router.get("/things", response_model=list[ThingOut])
def list_things(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[Thing]:
    return list(db.scalars(select(Thing).order_by(Thing.name)))
