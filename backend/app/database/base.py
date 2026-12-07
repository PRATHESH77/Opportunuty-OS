import uuid

from sqlalchemy import Column, DateTime, String
from sqlalchemy.orm import declarative_base, declared_attr

from app.core.time import utcnow_naive

Base = declarative_base()


def new_uuid() -> str:
    return str(uuid.uuid4())


class UUIDMixin:
    id = Column(String(36), primary_key=True, default=new_uuid)


class TimestampMixin:
    created_at = Column(DateTime, default=utcnow_naive, nullable=False, index=True)
    updated_at = Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False)


class WorkspaceMixin:
    @declared_attr
    def business_id(cls):  # noqa: N805
        return Column(String(36), nullable=False, index=True)
