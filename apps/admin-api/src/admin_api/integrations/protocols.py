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
    contact_email: str = ""


@dataclass(frozen=True)
class ExternalRef:
    external_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LicenseResult:
    ref: ExternalRef
    license_key: str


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
    temporary_password: str


class KeygateAdapter(Protocol):
    async def ensure_customer(self, ctx: ProvisioningContext) -> ExternalRef: ...

    async def ensure_license(
        self, customer_ref: ExternalRef, ctx: ProvisioningContext
    ) -> LicenseResult: ...

    async def revoke_license(self, license_ref: ExternalRef) -> None: ...

    async def delete_customer(self, customer_ref: ExternalRef) -> None: ...

    async def health(self) -> HealthResult: ...


class ConvoyAdapter(Protocol):
    async def ensure_project(self, ctx: ProvisioningContext) -> ExternalRef: ...

    async def ensure_endpoint(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        webhook_url: str,
        endpoint_secret: str,
        project_token: str | None = None,
    ) -> ExternalRef: ...

    async def ensure_source(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        profile: Any,
        hmac_secret: str | None = None,
        project_token: str | None = None,
    ) -> ExternalRef: ...

    async def update_source(
        self,
        project_ref: ExternalRef,
        source_id: str,
        *,
        profile: Any,
        hmac_secret: str,
        project_token: str | None = None,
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
        project_token: str | None = None,
    ) -> ExternalRef: ...

    async def delete_project(
        self, project_ref: ExternalRef, *, project_token: str | None = None
    ) -> None: ...

    async def health(self) -> HealthResult: ...


class N8nAdapter(Protocol):
    async def capabilities(self) -> bool: ...

    async def ensure_project(self, ctx: ProvisioningContext) -> ExternalRef: ...

    async def ensure_credential(
        self,
        project_ref: ExternalRef,
        ctx: ProvisioningContext,
        *,
        name: str,
        header_name: str,
        token: str,
    ) -> ExternalRef: ...

    async def ensure_workflow(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        ctx: ProvisioningContext,
        *,
        credential_ref: ExternalRef | None = None,
        parameters: dict[str, str] | None = None,
    ) -> ExternalRef: ...

    async def activate_workflow(self, workflow_ref: ExternalRef) -> None: ...

    async def delete_project(self, project_ref: ExternalRef) -> None: ...

    async def health(self) -> HealthResult: ...


class PostgresAdmin(Protocol):
    async def ensure_role(self, role_name: str, password_secret_ref: str) -> None: ...

    async def ensure_database(self, database_name: str, owner_role: str) -> None: ...

    async def delete_database(self, database_name: str) -> None: ...

    async def delete_role(self, role_name: str) -> None: ...

    async def health(self) -> HealthResult: ...


class DockerRuntime(Protocol):
    async def ensure_container(self, spec: ContainerSpec) -> ExternalRef: ...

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
    ) -> ExternalRef: ...

    async def run_bootstrap(self, instance_ref: ExternalRef) -> None: ...

    async def ensure_initial_users(
        self, instance_ref: ExternalRef, ctx: ProvisioningContext, users: list[UserSpec]
    ) -> list[UserResult]: ...

    async def delete_initial_users(
        self, instance_ref: ExternalRef, users: list[UserResult | str]
    ) -> None: ...

    async def delete_instance(self, instance_ref: ExternalRef) -> None: ...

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
