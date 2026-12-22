"""Declarative base. Importing app.models registers every table (Alembic-ready)."""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
