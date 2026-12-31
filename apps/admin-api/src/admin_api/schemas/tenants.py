from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from admin_api.domain.channels import Channel, CredentialStatus
from admin_api.domain.connections import ConnectionEnvironment, ConnectionStatus
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.provisioning import PanelUserRole
from admin_api.domain.tenant import TenantStatus
from admin_api.schemas.order_states import StateChange


class InitialUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: PanelUserRole


CountryCode = Literal["AR", "CL", "PE", "BO"]


class TenantCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    country_code: CountryCode
    plan_code: str = Field(min_length=1, max_length=64)
    channels: list[Channel] = Field(min_length=1)
    initial_users: list[InitialUser] = Field(default_factory=list, max_length=3)
    order_states: list[StateChange] = Field(default_factory=list, max_length=100)

    @field_validator("channels")
    @classmethod
    def channels_must_be_unique(cls, value: list[Channel]) -> list[Channel]:
        if len(set(value)) != len(value):
            raise ValueError("channels must be unique")
        return value

    @field_validator("initial_users")
    @classmethod
    def initial_users_must_be_unique(cls, value: list[InitialUser]) -> list[InitialUser]:
        emails = [str(user.email).lower() for user in value]
        if len(set(emails)) != len(emails):
            raise ValueError("initial_users emails must be unique")
        return value

    @field_validator("order_states")
    @classmethod
    def order_states_must_be_unique(cls, value: list[StateChange]) -> list[StateChange]:
        codes = [state.code for state in value]
        if len(set(codes)) != len(codes):
            raise ValueError("order_states codes must be unique")
        return value


class TenantRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    expected_name: str = Field(description="The name that the operator was seeing.")


class TenantName(BaseModel):
    tenant_id: uuid.UUID
    name: str
    slug: str


class ChannelConnectionState(BaseModel):
    environment: ConnectionEnvironment
    status: ConnectionStatus
    error_code: str | None


class ChannelState(BaseModel):
    channel: Channel
    credential_status: CredentialStatus
    webhook_url: str | None = None
    ingestion_status: SourceConfigStatus | None = None
    template_version: str | None = Field(
        default=None, description="Null in the older channels, until the next reconciliation."
    )
    connection: ChannelConnectionState | None = Field(
        default=None, description="Null if the channel uses the test format."
    )


class ComponentReferences(BaseModel):
    keygate_customer_id: str | None = None
    keygate_license_id: str | None = None
    convoy_project_id: str | None = None
    n8n_credential_id: str | None = None
    medusa_instance_id: str | None = None
    medusa_database_name: str | None = None
    redis_db_index: int | None = None


class HealthCheck(BaseModel):
    component: str
    status: str
    checked_at: datetime
    latency_ms: int | None = None
    error_code: str | None = None


class HealthCheckList(BaseModel):
    items: list[HealthCheck]


class ProvisioningStep(BaseModel):
    step_key: str
    step_order: int
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None
    attempts: int = 0


class ProvisioningResource(BaseModel):
    resource_type: str
    resource_key: str
    external_id: str | None = None
    status: str
    metadata: dict = Field(default_factory=dict)


class CleanupInfo(BaseModel):
    status: str
    retryable: bool
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ProvisioningAttemptSummary(BaseModel):
    attempt_id: str
    tenant_id: str
    status: str
    cleanup_status: str
    current_step: str | None = None
    failed_step: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cleanup_started_at: datetime | None = None
    cleanup_finished_at: datetime | None = None


class ProvisioningAttemptDetail(ProvisioningAttemptSummary):
    cleanup: CleanupInfo
    steps: list[ProvisioningStep] = Field(default_factory=list)
    resources: list[ProvisioningResource] = Field(default_factory=list)
    health_checks: list[HealthCheck] = Field(default_factory=list)


class ProvisioningAttemptList(BaseModel):
    items: list[ProvisioningAttemptSummary]


class TenantSummary(BaseModel):
    tenant_id: str
    name: str
    slug: str
    country_code: str
    plan_code: str
    status: TenantStatus
    channels: list[ChannelState]
    created_at: datetime
    updated_at: datetime
    current_attempt: ProvisioningAttemptSummary | None


class TenantDetail(TenantSummary):
    component_references: ComponentReferences
    health: list[HealthCheck]


class TenantListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tenant_id: uuid.UUID
    name: str
    slug: str
    country_code: str
    plan_code: str
    status: TenantStatus
    created_at: datetime
    channels_active: int = Field(description="Channels with their secret, except disabled ones.")
    channels_total: int


class TenantPage(BaseModel):
    items: list[TenantListItem]
    page: int
    page_size: int
    total: int


class Plan(BaseModel):
    code: str
    max_sources: int | None = Field(description="Null if the plan has no valid limit.")


class PlanList(BaseModel):
    items: list[Plan]
