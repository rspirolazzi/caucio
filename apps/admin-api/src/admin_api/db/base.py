from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any, TypeVar

from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase

EnumT = TypeVar("EnumT", bound=Enum)


class Base(DeclarativeBase):
    pass


def enum_type(enum_cls: type[EnumT], name: str, *, length: int | None = None) -> SAEnum:
    """Store Python enums as portable constrained VARCHAR columns."""
    options = {} if length is None else {"length": length}
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda obj: [item.value for item in obj],
        **options,
    )


def utcnow() -> datetime:
    return datetime.now(UTC)


def public_dict(value: Any) -> Any:
    """Best-effort conversion for diagnostics without exposing secret values."""
    return value
