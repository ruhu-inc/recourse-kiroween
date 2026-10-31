"""Declarative base and common columns.

All mutable entities carry an unguessable ID, UTC timestamps, a revision counter
and soft-deletion state, per docs/04 section 3.
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now,
        server_default=func.now(), nullable=False
    )


class IdMixin:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)


class RevisionMixin:
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
