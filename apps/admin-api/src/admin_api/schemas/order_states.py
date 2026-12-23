from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StateDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    kind: Literal["canonical", "custom"]
    is_terminal: bool
    position: int
    replaces_code: str | None = None


class StateTransition(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str = Field(alias="from")
    to: str


class StateChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$", max_length=64)
    label: str = Field(min_length=1, max_length=128)
    action: Literal["add", "replace"]
    after: str | None = Field(default=None, max_length=64)
    replaces_code: str | None = Field(default=None, max_length=64)


class OrderStateCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str
    version: int
    base_version: int | None = None
    active: bool
    source: Literal["base", "custom"]
    created_by: str | None = None
    created_at: datetime
    notes: str | None = None
    states: list[StateDefinition]
    transitions: list[StateTransition]


class CatalogVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    base_version: int = Field(ge=1)
    states: list[StateChange] = Field(default_factory=list, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class CatalogVersionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    base_version: int | None = None
    active: bool
    source: Literal["base", "custom"]
    created_by: str | None = None
    created_at: datetime
    notes: str | None = None


class CatalogVersionList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[CatalogVersionSummary]
