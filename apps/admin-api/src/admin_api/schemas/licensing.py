from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
)

from admin_api.domain.licensing import (
    LicenseAction,
    LicenseAuditAction,
    LicenseAuditOutcome,
    LicenseOperationStatus,
    LicenseStep,
    LicenseStepStatus,
)
from admin_api.domain.tenant import TenantStatus

Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)
]
LicenseMismatch = Literal["license_status", "license_plan", "license_missing"]


class SuspendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class ReactivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason | None = None


class PlanChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_code: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    # The one that the operator saw. If somebody else changed it meanwhile, nothing changes.
    expected_plan_code: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None


class LicenseOperationStepView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_key: LicenseStep
    status: LicenseStepStatus
    attempts: int
    error_code: str | None = None
    finished_at: datetime | None = None


class LicenseOperationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    operation_id: uuid.UUID = Field(validation_alias="id")
    tenant_id: uuid.UUID
    action: LicenseAction
    status: LicenseOperationStatus
    reason: str | None = None
    requested_by: str
    created_at: datetime
    finished_at: datetime | None = None
    steps: list[LicenseOperationStepView]


class LicenseReading(BaseModel):
    """State in Keygate at `checked_at`. It never includes the license key."""

    status: Literal[
        "active", "suspended", "revoked", "expired", "canceled", "other", "missing", "unavailable"
    ]
    plan_code: str | None = None
    checked_at: datetime


class TenantLicenseView(BaseModel):
    tenant_id: uuid.UUID
    tenant_status: TenantStatus
    plan_code: str
    max_sources: int | None = None
    enabled_sources: int
    license: LicenseReading
    mismatches: list[LicenseMismatch]
    current_operation: LicenseOperationView | None = None


class LicenseAuditDetails(BaseModel):
    from_plan: str | None = None
    to_plan: str | None = None
    failed_steps: list[str] | None = None
    error_code: str | None = None
    excess_sources: int | None = None

    @model_serializer(mode="wrap")
    def _only_what_applies(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {key: value for key, value in handler(self).items() if value is not None}


class LicenseAuditEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID | None = None
    action: LicenseAuditAction
    outcome: LicenseAuditOutcome
    actor: str
    reason: str | None = None
    occurred_at: datetime
    details: LicenseAuditDetails


class LicenseAuditPage(BaseModel):
    items: list[LicenseAuditEntry]
    next_cursor: str | None = None
