from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import PanelUserRole


class IntegrationError(Exception):
    """Stable error raised by a provisioning adapter."""

    def __init__(self, code: str, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.transient = transient


class RecordList(list[dict[str, Any]]):
    """What was read from a service. `truncated` if there are more, older ones."""

    truncated = False


def medusa_internal_url(slug: str) -> str:
    """Address of a tenant's Medusa inside the platform network."""
    return f"http://medusa-backend-{slug}:9000"


@dataclass(frozen=True)
class ProvisioningContext:
    tenant_id: uuid.UUID
    attempt_id: uuid.UUID
    slug: str
    tenant_name: str
    country_code: str
    plan_code: str
    channels: tuple[Channel, ...]
    platform_domain: str


@dataclass(frozen=True)
class ExternalRef:
    external_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LicenseResult:
    ref: ExternalRef
    license_key: str


@dataclass(frozen=True)
class PlanInfo:
    code: str
    external_id: str
    # None if the plan has no valid limit. It never means unlimited.
    max_sources: int | None


@dataclass(frozen=True)
class LicenseState:
    status: str
    plan_code: str | None
    max_sources: int | None
    usable: bool


@dataclass(frozen=True)
class SecretRef:
    name: str
    store_reference: str
    version: int = 1


@dataclass(frozen=True)
class HealthResult:
    component: str
    healthy: bool
    latency_ms: int | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class ContainerSpec:
    name: str
    image: str
    environment: dict[str, str] = field(default_factory=dict)
    secret_environment: dict[str, SecretRef] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    network: str = "platform"
    memory_limit: str = "512m"
    cpu_limit: float = 1.0
    command: tuple[str, ...] | None = None


@dataclass(frozen=True)
class UserSpec:
    email: str
    role: PanelUserRole


@dataclass(frozen=True)
class UserResult:
    external_id: str
    email: str
    role: PanelUserRole


class KeygateAdapter(Protocol):
    async def ensure_customer(self, ctx: ProvisioningContext) -> ExternalRef: ...

    async def ensure_license(
        self, customer_ref: ExternalRef, ctx: ProvisioningContext
    ) -> LicenseResult: ...

    async def list_plans(self) -> list[PlanInfo]: ...

    async def get_plan(self, plan_code: str) -> PlanInfo: ...

    async def get_license(self, license_ref: ExternalRef) -> LicenseState | None: ...

    async def suspend_license(self, license_ref: ExternalRef) -> None: ...

    async def reinstate_license(self, license_ref: ExternalRef) -> None: ...

    async def change_plan(self, license_ref: ExternalRef, plan: PlanInfo) -> None: ...

    async def revoke_license(self, license_ref: ExternalRef) -> None: ...

    async def delete_customer(self, customer_ref: ExternalRef) -> None: ...

    async def health(self) -> HealthResult: ...


class ConvoyAdapter(Protocol):
    async def ensure_project(self) -> ExternalRef: ...

    async def ensure_endpoint(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        webhook_url: str,
        endpoint_secret: str,
    ) -> ExternalRef: ...

    async def ensure_source(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        profile: Any,
        hmac_secret: str | None = None,
    ) -> ExternalRef: ...

    async def update_source(
        self,
        project_ref: ExternalRef,
        source_id: str,
        *,
        profile: Any,
        hmac_secret: str,
    ) -> None: ...

    async def ensure_subscription(
        self,
        project_ref: ExternalRef,
        source_ref: ExternalRef,
        endpoint_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        retry_policy: dict[str, Any] | None = None,
    ) -> ExternalRef: ...

    async def pause_endpoint(self, project_ref: ExternalRef, endpoint_id: str) -> None: ...

    async def activate_endpoint(self, project_ref: ExternalRef, endpoint_id: str) -> None: ...

    async def delete_tenant(self, project_ref: ExternalRef, slug: str) -> None: ...

    async def delete_channel(
        self, project_ref: ExternalRef, slug: str, channel: Channel
    ) -> None: ...

    async def list_events(
        self, project_id: str, *, source_id: str, params: dict[str, Any] | None = None
    ) -> RecordList: ...

    async def list_event_deliveries(
        self, project_id: str, *, endpoint_id: str, params: dict[str, Any] | None = None
    ) -> RecordList: ...

    async def health(self) -> HealthResult: ...


class N8nAdapter(Protocol):
    async def ensure_credential(
        self, ctx: ProvisioningContext, *, header_name: str, token: str
    ) -> ExternalRef: ...

    async def ensure_workflow(
        self,
        channel: Channel,
        ctx: ProvisioningContext,
        *,
        profile: Any,
        credential_ref: ExternalRef | None = None,
        parameters: dict[str, str] | None = None,
    ) -> ExternalRef: ...

    async def activate_workflow(self, workflow_ref: ExternalRef) -> None: ...

    async def deactivate_workflow(self, workflow_ref: ExternalRef) -> None: ...

    async def delete_channel(self, slug: str, channel: Channel) -> None: ...

    async def delete_tenant(self, slug: str) -> None: ...

    async def health(self) -> HealthResult: ...


class PostgresAdmin(Protocol):
    async def ensure_role(self, role_name: str, password_secret_ref: str) -> None: ...

    async def ensure_database(self, database_name: str, owner_role: str) -> None: ...

    async def delete_database(self, database_name: str) -> None: ...

    async def delete_role(self, role_name: str) -> None: ...

    async def health(self) -> HealthResult: ...


class DockerRuntime(Protocol):
    async def ensure_container(self, spec: ContainerSpec) -> ExternalRef: ...

    async def replace_container(self, spec: ContainerSpec) -> ExternalRef: ...

    async def confirm_replacement(self, name: str) -> None: ...

    async def restore_previous(self, name: str) -> None: ...

    async def remove_container(self, name: str) -> None: ...

    async def get_container_status(self, name: str) -> str: ...

    async def wait_healthy(self, name: str, timeout: float) -> HealthResult: ...


class MedusaAdapter(Protocol):
    async def ensure_instance(
        self,
        ctx: ProvisioningContext,
        runtime_spec: ContainerSpec,
        *,
        internal_token: str | None = None,
        replace_existing: bool = False,
    ) -> ExternalRef: ...

    async def run_bootstrap(self, instance_ref: ExternalRef) -> None: ...

    async def ensure_initial_users(
        self, instance_ref: ExternalRef, ctx: ProvisioningContext, users: list[UserSpec]
    ) -> list[UserResult]: ...

    async def delete_initial_users(
        self, instance_ref: ExternalRef, user_ids: list[str]
    ) -> None: ...

    async def delete_instance(self, instance_ref: ExternalRef) -> None: ...

    async def list_panel_users(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> list[dict[str, Any]]: ...

    async def create_panel_user(
        self,
        instance_ref: ExternalRef,
        email: str,
        role: PanelUserRole,
        password: str,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]: ...

    async def change_panel_user_role(
        self,
        instance_ref: ExternalRef,
        user_id: str,
        role: PanelUserRole,
        expected_role: PanelUserRole,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]: ...

    async def revoke_panel_user(
        self, instance_ref: ExternalRef, user_id: str, *, internal_token: str | None = None
    ) -> None: ...

    async def set_temporary_password(
        self,
        instance_ref: ExternalRef,
        user_id: str,
        password: str,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]: ...

    async def set_merchant_name(
        self, instance_ref: ExternalRef, name: str, *, internal_token: str | None = None
    ) -> None: ...

    async def is_suspended(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> bool: ...

    async def set_suspended(
        self, instance_ref: ExternalRef, suspended: bool, *, internal_token: str | None = None
    ) -> None: ...

    async def report_ingestion_failure(
        self,
        instance_ref: ExternalRef,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> None: ...

    async def report_credentials_rejected(
        self, instance_ref: ExternalRef, channel: str, *, internal_token: str | None = None
    ) -> None: ...

    async def count_open_channel_orders(
        self, instance_ref: ExternalRef, channel: str, *, internal_token: str | None = None
    ) -> int: ...

    async def compare_channel_orders(
        self,
        instance_ref: ExternalRef,
        channel: str,
        order_ids: list[str],
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]: ...

    async def health(self, instance_ref: ExternalRef) -> HealthResult: ...


class SecretStore(Protocol):
    async def put(self, name: str, value: str) -> SecretRef: ...

    async def read(self, store_reference: str) -> str: ...

    async def delete(self, store_reference: str) -> None: ...

    async def health(self) -> HealthResult: ...


class HealthProbe(Protocol):
    async def check_component(
        self, component: str, ctx: ProvisioningContext, medusa_ref: ExternalRef | None = None
    ) -> HealthResult: ...

    async def check_all(
        self, ctx: ProvisioningContext, medusa_ref: ExternalRef | None = None
    ) -> list[HealthResult]: ...
