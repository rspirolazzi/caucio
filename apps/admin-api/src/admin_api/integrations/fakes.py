from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import PanelUserRole
from admin_api.integrations.protocols import (
    ContainerSpec,
    ExternalRef,
    HealthResult,
    IntegrationError,
    LicenseResult,
    ProvisioningContext,
    SecretRef,
    UserResult,
    UserSpec,
)


async def _maybe_fail(state: FakeState, failure_step: str, step: str) -> None:
    if state.latency_seconds:
        await asyncio.sleep(state.latency_seconds)
    if failure_step and failure_step == step:
        raise IntegrationError("PROVISIONING_STEP_FAILED", f"Injected failure at {step}")


@dataclass
class FakeState:
    latency_seconds: float = 0.0
    customers: dict[str, str] = field(default_factory=dict)
    licenses: dict[str, dict[str, Any]] = field(default_factory=dict)
    convoy_projects: dict[str, dict[str, Any]] = field(default_factory=dict)
    n8n_projects: dict[str, dict[str, Any]] = field(default_factory=dict)
    databases: dict[str, str] = field(default_factory=dict)
    roles: set[str] = field(default_factory=set)
    containers: dict[str, ContainerSpec] = field(default_factory=dict)
    medusa_users: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    medusa_orders: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    medusa_order_alerts: list[dict[str, Any]] = field(default_factory=list)
    medusa_order_state_catalogs: dict[str, list[dict[str, Any]]] = field(
        default_factory=dict
    )
    medusa_order_history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    secrets: dict[str, tuple[str, int]] = field(default_factory=dict)
    traefik_routes: dict[str, dict[str, Any]] = field(default_factory=dict)


class FakeKeygate:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def ensure_customer(self, ctx: ProvisioningContext) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "keygate_customer")
        key = str(ctx.tenant_id)
        if key not in self.state.customers:
            self.state.customers[key] = f"kg-customer-{uuid.uuid4().hex[:12]}"
        return ExternalRef(self.state.customers[key], {"tenant_id": key})

    async def ensure_license(
        self, customer_ref: ExternalRef, ctx: ProvisioningContext
    ) -> LicenseResult:
        await _maybe_fail(self.state, self.failure_step, "keygate_license")
        key = f"{customer_ref.external_id}:{ctx.plan_code}"
        if key not in self.state.licenses:
            self.state.licenses[key] = {
                "id": f"kg-license-{uuid.uuid4().hex[:12]}",
                "license_key": f"fake-license-{uuid.uuid4().hex}",
                "plan_code": ctx.plan_code,
            }
        license_data = self.state.licenses[key]
        return LicenseResult(
            ExternalRef(license_data["id"], {"plan_code": ctx.plan_code}),
            license_data["license_key"],
        )

    async def revoke_license(self, license_ref: ExternalRef) -> None:
        for data in self.state.licenses.values():
            if data["id"] == license_ref.external_id:
                data["revoked"] = "true"

    async def delete_customer(self, customer_ref: ExternalRef) -> None:
        for key, value in list(self.state.customers.items()):
            if value == customer_ref.external_id:
                self.state.customers.pop(key, None)

    async def health(self) -> HealthResult:
        return HealthResult("keygate", True)


class FakeConvoy:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def ensure_project(self, ctx: ProvisioningContext) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "convoy_project")
        key = str(ctx.tenant_id)
        project = self.state.convoy_projects.get(key)
        if project is None:
            project = {
                "id": f"convoy-project-{uuid.uuid4().hex[:12]}",
                "sources": {},
                "source_urls": {},
                "source_verifiers": {},
                "endpoints": {},
                "endpoint_urls": {},
                "subscriptions": {},
                "events": [],
                "event_deliveries": [],
                "api_key": f"fake-project-key-{uuid.uuid4().hex[:12]}",
            }
            self.state.convoy_projects[key] = project
        return ExternalRef(
            project["id"],
            {"owner_id": key, "project_api_key": project["api_key"]},
        )

    async def ensure_endpoint(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        webhook_url: str,
        endpoint_secret: str,
        project_token: str | None = None,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "convoy_endpoint")
        project = self._project_by_id(project_ref.external_id)
        if project is None:
            raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "Convoy project missing")
        if channel.value not in project["endpoints"]:
            project["endpoints"][channel.value] = f"convoy-endpoint-{uuid.uuid4().hex[:12]}"
        project["endpoint_urls"][channel.value] = webhook_url
        return ExternalRef(
            project["endpoints"][channel.value],
            {"channel": channel.value, "url": webhook_url, "owner_id": str(ctx.tenant_id)},
        )

    async def ensure_source(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        profile: Any,
        hmac_secret: str | None = None,
        project_token: str | None = None,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, f"convoy_source:{channel.value}")
        project = self._project_by_id(project_ref.external_id)
        if project is None:
            raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "Convoy project missing")
        if channel.value not in project["sources"]:
            project["sources"][channel.value] = f"convoy-source-{uuid.uuid4().hex[:12]}"
            project["source_urls"][channel.value] = (
                f"http://convoy:5005/ingest/{project['sources'][channel.value]}"
            )
        if hmac_secret:
            project["source_verifiers"][channel.value] = "configured"
        return ExternalRef(
            project["sources"][channel.value],
            {
                "channel": channel.value,
                "url": project["source_urls"][channel.value],
                "profile_version": getattr(profile, "profile_version", "test-v1"),
            },
        )

    async def update_source(
        self,
        project_ref: ExternalRef,
        source_id: str,
        *,
        profile: Any,
        hmac_secret: str,
        project_token: str | None = None,
    ) -> None:
        project = self._project_by_id(project_ref.external_id)
        if project is None:
            raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "Convoy project missing")
        for channel, value in project["sources"].items():
            if value == source_id:
                project["source_verifiers"][channel] = "configured"
                return
        raise IntegrationError("CONVOY_SOURCE_NOT_FOUND", "Convoy source missing")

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
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, f"convoy_source:{channel.value}")
        project = self._project_by_id(project_ref.external_id)
        if project is None:
            raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "Convoy project missing")
        if channel.value not in project["subscriptions"]:
            project["subscriptions"][channel.value] = (
                f"convoy-subscription-{uuid.uuid4().hex[:12]}"
            )
        return ExternalRef(project["subscriptions"][channel.value])

    def _project_by_id(self, project_id: str) -> dict[str, Any] | None:
        return next(
            (project for project in self.state.convoy_projects.values() if project["id"] == project_id),
            None,
        )

    async def list_events(
        self,
        project_id: str,
        *,
        project_token: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        project = self._project_by_id(project_id)
        if project is None:
            raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "Convoy project missing")
        return list(project.get("events", []))

    async def list_event_deliveries(
        self,
        project_id: str,
        *,
        project_token: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        project = self._project_by_id(project_id)
        if project is None:
            raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "Convoy project missing")
        return list(project.get("event_deliveries", []))

    async def delete_project(self, project_ref: ExternalRef) -> None:
        for key, project in list(self.state.convoy_projects.items()):
            if project["id"] == project_ref.external_id:
                self.state.convoy_projects.pop(key, None)

    async def health(self) -> HealthResult:
        return HealthResult("convoy", True)


class FakeN8n:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step
        self.capabilities_enabled = True

    async def capabilities(self) -> bool:
        return self.capabilities_enabled

    async def ensure_project(self, ctx: ProvisioningContext) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "n8n_project")
        if not self.capabilities_enabled:
            raise IntegrationError("N8N_PROJECTS_UNAVAILABLE", "n8n projects are unavailable")
        key = str(ctx.tenant_id)
        project = self.state.n8n_projects.get(key)
        if project is None:
            project = {
                "id": f"n8n-project-{uuid.uuid4().hex[:12]}",
                "workflows": {},
                "credentials": {},
            }
            self.state.n8n_projects[key] = project
        return ExternalRef(project["id"])

    async def ensure_credential(
        self,
        project_ref: ExternalRef,
        ctx: ProvisioningContext,
        *,
        name: str,
        header_name: str,
        token: str,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "n8n_credential")
        project = next(
            (item for item in self.state.n8n_projects.values() if item["id"] == project_ref.external_id),
            None,
        )
        if project is None:
            raise IntegrationError("N8N_PROJECT_NOT_FOUND", "n8n project missing")
        if name not in project["credentials"]:
            project["credentials"][name] = f"n8n-credential-{uuid.uuid4().hex[:12]}"
        return ExternalRef(project["credentials"][name], {"name": name})

    async def ensure_workflow(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        ctx: ProvisioningContext,
        *,
        credential_ref: ExternalRef | None = None,
        parameters: dict[str, str] | None = None,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, f"n8n_workflow:{channel.value}")
        project = next(
            (item for item in self.state.n8n_projects.values() if item["id"] == project_ref.external_id),
            None,
        )
        if project is None:
            raise IntegrationError("N8N_PROJECT_NOT_FOUND", "n8n project missing")
        if channel.value not in project["workflows"]:
            project["workflows"][channel.value] = f"n8n-workflow-{uuid.uuid4().hex[:12]}"
        return ExternalRef(
            project["workflows"][channel.value],
            {
                "channel": channel.value,
                "webhook_path": f"webhooks/{ctx.slug}/{channel.value}",
                "credential_id": credential_ref.external_id if credential_ref else None,
                "template_version": "fake-v1",
                "mapping_version": (parameters or {}).get("mapping_version", "test-v1"),
            },
        )

    async def activate_workflow(self, workflow_ref: ExternalRef) -> None:
        return None

    async def delete_project(self, project_ref: ExternalRef) -> None:
        for key, project in list(self.state.n8n_projects.items()):
            if project["id"] == project_ref.external_id:
                self.state.n8n_projects.pop(key, None)

    async def health(self) -> HealthResult:
        return HealthResult("n8n", True)


class FakePostgresAdmin:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def ensure_role(self, role_name: str, password_secret_ref: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "tenant_database")
        self.state.roles.add(role_name)

    async def ensure_database(self, database_name: str, owner_role: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "tenant_database")
        self.state.databases[database_name] = owner_role

    async def delete_database(self, database_name: str) -> None:
        self.state.databases.pop(database_name, None)

    async def delete_role(self, role_name: str) -> None:
        self.state.roles.discard(role_name)

    async def health(self) -> HealthResult:
        return HealthResult("postgres", True)


class FakeDockerRuntime:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def ensure_container(self, spec: ContainerSpec) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "medusa_instance")
        self.state.containers[spec.name] = spec
        return ExternalRef(spec.name)

    async def remove_container(self, name: str) -> None:
        self.state.containers.pop(name, None)

    async def get_container_status(self, name: str) -> str:
        return "running" if name in self.state.containers else "missing"

    async def wait_healthy(self, name: str, timeout: float) -> HealthResult:
        return HealthResult("docker", name in self.state.containers)


class FakeMedusa:
    def __init__(
        self,
        state: FakeState,
        docker_runtime: FakeDockerRuntime,
        failure_step: str = "",
    ) -> None:
        self.state = state
        self.docker_runtime = docker_runtime
        self.failure_step = failure_step
        self._instances: dict[str, str] = {}
        self._tokens: dict[str, str] = {}

    async def ensure_instance(
        self,
        ctx: ProvisioningContext,
        runtime_spec: ContainerSpec,
        *,
        internal_token: str | None = None,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "medusa_instance")
        ref = await self.docker_runtime.ensure_container(runtime_spec)
        self._instances[ref.external_id] = str(ctx.tenant_id)
        if internal_token:
            self._tokens[ref.external_id] = internal_token
        self.state.medusa_users.setdefault(str(ctx.tenant_id), [])
        return ref

    async def run_bootstrap(self, instance_ref: ExternalRef) -> None:
        await _maybe_fail(self.state, self.failure_step, "medusa_bootstrap")
        if instance_ref.external_id not in self.state.containers:
            raise IntegrationError("MEDUSA_BOOTSTRAP_FAILED", "Medusa container is missing")

    async def ensure_initial_users(
        self, instance_ref: ExternalRef, ctx: ProvisioningContext, users: list[UserSpec]
    ) -> list[UserResult]:
        await _maybe_fail(self.state, self.failure_step, "initial_users")
        stored = self.state.medusa_users.setdefault(str(ctx.tenant_id), [])
        results: list[UserResult] = []
        for user in users:
            existing = next(
                (item for item in stored if item["email"].lower() == str(user.email).lower()),
                None,
            )
            if existing is None:
                existing = {
                    "external_id": f"medusa-user-{uuid.uuid4().hex[:12]}",
                    "email": str(user.email),
                    "role": user.role.value,
                    "temporary_password": f"Tmp-{uuid.uuid4().hex}",
                }
                stored.append(existing)
            results.append(
                UserResult(
                    external_id=existing["external_id"],
                    email=existing["email"],
                    role=PanelUserRole(existing["role"]),
                    temporary_password=existing["temporary_password"],
                )
            )
        return results

    async def delete_initial_users(
        self, instance_ref: ExternalRef, users: list[UserResult | str]
    ) -> None:
        emails = {
            item if isinstance(item, str) else item.email
            for item in users
        }
        for tenant_users in self.state.medusa_users.values():
            tenant_users[:] = [
                item for item in tenant_users if item["email"] not in emails
            ]

    async def delete_instance(self, instance_ref: ExternalRef) -> None:
        await self.docker_runtime.remove_container(instance_ref.external_id)
        self._instances.pop(instance_ref.external_id, None)

    async def upsert_order(
        self, tenant_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        orders = self.state.medusa_orders.setdefault(tenant_id, [])
        existing = next(
            (
                item
                for item in orders
                if item["channel"] == payload["channel"]
                and item["external_order_id"] == payload["external_order_id"]
            ),
            None,
        )
        if existing is None:
            existing = {
                "id": f"medusa-order-{uuid.uuid4().hex[:12]}",
                "tenant_id": tenant_id,
                "channel": payload["channel"],
                "external_order_id": payload["external_order_id"],
                "status": payload.get("status") or "CREATED",
                "raw_status": payload.get("raw_status"),
                "status_mapping_missing": bool(payload.get("mapping_missing")),
                "customer": payload.get("customer"),
                "items": payload.get("items", []),
                "total": payload.get("total"),
                "currency": payload.get("currency"),
                "created_at": payload.get("created_at"),
                "updated_at": payload.get("updated_at"),
            }
            orders.append(existing)
        else:
            for key in ("status", "raw_status", "customer", "items", "total", "currency", "updated_at"):
                if key in payload and payload[key] is not None:
                    existing[key] = payload[key]
            existing["status_mapping_missing"] = bool(payload.get("mapping_missing"))
        if payload.get("mapping_missing"):
            alert = {
                "id": f"medusa-alert-{uuid.uuid4().hex[:12]}",
                "order_id": existing["id"],
                "tenant_id": tenant_id,
                "channel": payload["channel"],
                "external_order_id": payload["external_order_id"],
                "event_id": payload.get("event_id"),
                "raw_status": payload.get("raw_status"),
                "canonical_status": existing["status"],
                "detected_at": payload.get("detected_at") or existing["updated_at"],
                "resolved_at": None,
            }
            self.state.medusa_order_alerts.append(alert)
        return existing

    async def list_order_alerts(
        self,
        instance_ref: ExternalRef,
        *,
        channel: str | None = None,
        resolved: bool | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        tenant_id = self._instances.get(instance_ref.external_id)
        alerts = [
            alert
            for alert in self.state.medusa_order_alerts
            if alert["tenant_id"] == tenant_id
        ]
        if channel:
            alerts = [alert for alert in alerts if alert["channel"] == channel]
        if resolved is True:
            alerts = [alert for alert in alerts if alert.get("resolved_at")]
        if resolved is False:
            alerts = [alert for alert in alerts if not alert.get("resolved_at")]
        return alerts[:limit]

    _BASE_STATES = [
        ("CREATED", "order.status.created", "Creado", False, 1),
        ("IN_PREPARATION", "order.status.in_preparation", "En preparación", False, 2),
        ("READY", "order.status.ready", "Listo / Preparado", False, 3),
        ("IN_TRANSIT", "order.status.in_transit", "En viaje / Enviado", False, 4),
        ("DELIVERED", "order.status.delivered", "Entregado", True, 5),
        ("CANCELLED", "order.status.cancelled", "Cancelado", True, 6),
        ("FAILED", "order.status.failed", "Fallido", True, 7),
    ]

    def _base_catalog(self, tenant_id: str) -> dict[str, Any]:
        catalogs = self.state.medusa_order_state_catalogs.setdefault(tenant_id, [])
        if catalogs:
            return catalogs[0]
        definitions = [
            {
                "code": code,
                "label": label,
                "kind": "canonical",
                "is_terminal": terminal,
                "position": position,
                "replaces_code": None,
            }
            for code, _label_key, label, terminal, position in self._BASE_STATES
        ]
        catalog = {
            "version": 1,
            "base_version": None,
            "active": True,
            "source": "base",
            "created_by": "system",
            "created_at": datetime.now(UTC).isoformat(),
            "notes": "Canonical base catalog",
            "states": definitions,
            "transitions": self._edges(definitions),
            "client_request_id": None,
        }
        catalogs.append(catalog)
        return catalog

    @staticmethod
    def _edges(definitions: list[dict[str, Any]]) -> list[dict[str, str]]:
        closures = [item for item in definitions if item["code"] in {"CANCELLED", "FAILED"}]
        flow = sorted(
            [item for item in definitions if item["code"] not in {"CANCELLED", "FAILED"}],
            key=lambda item: item["position"],
        )
        edges: dict[tuple[str, str], dict[str, str]] = {}
        for index in range(len(flow) - 1):
            edges[(flow[index]["code"], flow[index + 1]["code"])] = {
                "from": flow[index]["code"],
                "to": flow[index + 1]["code"],
            }
        for definition in flow:
            if definition["is_terminal"]:
                continue
            for closure in closures:
                edges[(definition["code"], closure["code"])] = {
                    "from": definition["code"],
                    "to": closure["code"],
                }
        return list(edges.values())

    def _tenant_catalogs(self, instance_ref: ExternalRef) -> list[dict[str, Any]]:
        tenant_id = self._instances.get(instance_ref.external_id)
        if tenant_id is None:
            raise IntegrationError("MEDUSA_NOT_AVAILABLE", "Unknown Medusa instance")
        self._base_catalog(tenant_id)
        return self.state.medusa_order_state_catalogs[tenant_id]

    async def get_order_state_catalog(
        self,
        instance_ref: ExternalRef,
        *,
        version: int | None = None,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        catalogs = self._tenant_catalogs(instance_ref)
        if version is None:
            active = next((item for item in catalogs if item["active"]), None)
            if active is None:
                raise IntegrationError("STATE_NOT_FOUND", "Active order state catalog not found")
            return self._catalog_view(active)
        selected = next((item for item in catalogs if item["version"] == version), None)
        if selected is None:
            raise IntegrationError("STATE_NOT_FOUND", "Order state catalog version not found")
        return self._catalog_view(selected)

    async def list_order_state_versions(
        self,
        instance_ref: ExternalRef,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        catalogs = self._tenant_catalogs(instance_ref)
        return {
            "items": [
                {
                    "version": item["version"],
                    "base_version": item["base_version"],
                    "active": item["active"],
                    "source": item["source"],
                    "created_by": item["created_by"],
                    "created_at": item["created_at"],
                    "notes": item["notes"],
                }
                for item in sorted(catalogs, key=lambda row: row["version"], reverse=True)
            ]
        }

    @staticmethod
    def _catalog_view(catalog: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in catalog.items()
            if key != "client_request_id"
        }

    async def create_order_state_catalog(
        self,
        instance_ref: ExternalRef,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        catalogs = self._tenant_catalogs(instance_ref)
        client_request_id = payload.get("client_request_id")
        replay = next(
            (item for item in catalogs if item.get("client_request_id") == client_request_id),
            None,
        )
        if replay is not None:
            return self._catalog_view(replay)
        active = next((item for item in catalogs if item["active"]), None)
        if active is None or active["version"] != payload.get("base_version"):
            raise IntegrationError(
                "STATE_CATALOG_VERSION_CONFLICT",
                "base_version is not the active catalog version",
            )
        definitions = [dict(item) for item in active["states"]]
        changes = payload.get("states") or []
        seen: set[str] = set()
        for change in changes:
            code = str(change.get("code", ""))
            label = str(change.get("label", ""))
            if not code or code in seen or any(item["code"] == code for item in definitions):
                raise IntegrationError("STATE_KEY_CONFLICT", f"State code {code} already exists")
            seen.add(code)
            if code in {"CREATED", "CANCELLED", "FAILED"}:
                raise IntegrationError(
                    "STATE_REPLACEMENT_NOT_ALLOWED",
                    "CREATED, CANCELLED and FAILED cannot be replaced",
                )
            if change.get("action") == "add":
                after = change.get("after")
                index = next(
                    (idx for idx, item in enumerate(definitions) if item["code"] == after),
                    None,
                )
                if index is None or definitions[index]["is_terminal"]:
                    raise IntegrationError("INVALID_STATE_CATALOG", "invalid after")
                definitions.insert(
                    index + 1,
                    {
                        "code": code,
                        "label": label,
                        "kind": "custom",
                        "is_terminal": False,
                        "position": index + 2,
                        "replaces_code": None,
                    },
                )
            elif change.get("action") == "replace":
                replaces = change.get("replaces_code")
                index = next(
                    (idx for idx, item in enumerate(definitions) if item["code"] == replaces),
                    None,
                )
                if index is None:
                    raise IntegrationError("INVALID_STATE_CATALOG", "unknown replaces_code")
                target = definitions[index]
                if target["kind"] != "canonical" or target["code"] in {
                    "CREATED",
                    "CANCELLED",
                    "FAILED",
                }:
                    raise IntegrationError(
                        "STATE_REPLACEMENT_NOT_ALLOWED",
                        "Only canonical intermediate or DELIVERED states can be replaced",
                    )
                definitions[index] = {
                    "code": code,
                    "label": label,
                    "kind": "custom",
                    "is_terminal": target["code"] == "DELIVERED",
                    "position": target["position"],
                    "replaces_code": target["code"],
                }
            else:
                raise IntegrationError("INVALID_STATE_CATALOG", "Unknown catalog action")
        definitions.sort(key=lambda item: item["position"])
        for index, definition in enumerate(definitions, start=1):
            definition["position"] = index
        next_version = max(item["version"] for item in catalogs) + 1
        active["active"] = False
        catalog = {
            "version": next_version,
            "base_version": active["version"],
            "active": True,
            "source": "custom",
            "created_by": "platform",
            "created_at": datetime.now(UTC).isoformat(),
            "notes": payload.get("notes"),
            "states": definitions,
            "transitions": self._edges(definitions),
            "client_request_id": client_request_id,
        }
        catalogs.append(catalog)
        return self._catalog_view(catalog)

    async def get_order_status_history(
        self,
        instance_ref: ExternalRef,
        order_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        tenant_id = self._instances.get(instance_ref.external_id)
        if tenant_id is None:
            raise IntegrationError("STATE_NOT_FOUND", "Order not found")
        rows = list(self.state.medusa_order_history.get(order_id, []))
        return {"items": rows[:limit], "next_cursor": None}

    async def transition_order_status(
        self,
        instance_ref: ExternalRef,
        order_id: str,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        catalogs = self._tenant_catalogs(instance_ref)
        active = next((item for item in catalogs if item["active"]), None)
        if active is None:
            raise IntegrationError("STATE_NOT_FOUND", "No active order state catalog")
        order = next(
            (
                item
                for orders in self.state.medusa_orders.values()
                for item in orders
                if item.get("id") == order_id
            ),
            None,
        )
        if order is None:
            raise IntegrationError("STATE_NOT_FOUND", "Order not found")
        actor = payload.get("actor") or {}
        if actor.get("type") == "user":
            allowed = any(
                item.get("role") in {"admin", "write"}
                for users in self.state.medusa_users.values()
                for item in users
                if item.get("external_id") == actor.get("id")
                or item.get("email") == actor.get("id")
            )
            if not allowed:
                raise IntegrationError("FORBIDDEN", "The actor cannot transition order states")
        target = str(payload.get("to_status", ""))
        current = str(order.get("status") or "CREATED")
        idempotency = payload.get("idempotency_key")
        history = self.state.medusa_order_history.setdefault(order_id, [])
        existing = next(
            (
                item
                for item in history
                if idempotency and item.get("idempotency_key") == idempotency
            ),
            None,
        )
        if existing is not None:
            return {
                "order_id": order_id,
                "from_status": existing["from_status"] or "",
                "to_status": existing["to_status"],
                "history_id": existing["id"],
                "catalog_version": existing["catalog_version"],
                "changed_by": existing["changed_by"],
                "changed_by_type": existing["changed_by_type"],
                "occurred_at": existing["occurred_at"],
                "idempotent": True,
            }
        if target != current:
            allowed = any(
                item["from"] == current and item["to"] == target
                for item in active["transitions"]
            )
            if not allowed:
                raise IntegrationError(
                    "INVALID_STATE_TRANSITION",
                    f"Transition {current} -> {target} is not allowed",
                )
        entry = {
            "id": f"history-{uuid.uuid4().hex[:12]}",
            "order_id": order_id,
            "from_status": current,
            "to_status": target,
            "changed_by": str(actor.get("id", "system")),
            "changed_by_type": "user" if actor.get("type") == "user" else "system",
            "channel": str(payload.get("channel", "panel")),
            "event_id": None,
            "idempotency_key": idempotency,
            "catalog_version": int(order.get("state_catalog_version") or 1),
            "reason": payload.get("reason"),
            "metadata": None,
            "occurred_at": datetime.now(UTC).isoformat(),
        }
        if target != current:
            history.append(entry)
            order["status"] = target
        return {
            "order_id": order_id,
            "from_status": current,
            "to_status": target,
            "history_id": entry["id"],
            "catalog_version": entry["catalog_version"],
            "changed_by": entry["changed_by"],
            "changed_by_type": entry["changed_by_type"],
            "occurred_at": entry["occurred_at"],
            "idempotent": target == current,
        }

    async def health(self, instance_ref: ExternalRef) -> HealthResult:
        healthy = instance_ref.external_id in self.state.containers
        return HealthResult("medusa", healthy, error_code=None if healthy else "MEDUSA_UNHEALTHY")


class FakeSecretStore:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def put(self, name: str, value: str) -> SecretRef:
        await _maybe_fail(self.state, self.failure_step, "prepare_secrets")
        version = self.state.secrets.get(name, ("", 0))[1] + 1
        self.state.secrets[name] = (value, version)
        return SecretRef(name=name, store_reference=name, version=version)

    async def read(self, store_reference: str) -> str:
        value = self.state.secrets.get(store_reference)
        if value is None:
            raise IntegrationError("SECRET_NOT_FOUND", "Secret reference not found")
        return value[0]

    async def delete(self, store_reference: str) -> None:
        self.state.secrets.pop(store_reference, None)

    async def health(self) -> HealthResult:
        return HealthResult("secrets", True)


class FakeHealthProbe:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def check_component(
        self, component: str, ctx: ProvisioningContext, medusa_ref: ExternalRef | None = None
    ) -> HealthResult:
        await _maybe_fail(self.state, self.failure_step, "health_check")
        if component == "medusa":
            healthy = medusa_ref is not None and medusa_ref.external_id in self.state.containers
            return HealthResult("medusa", healthy, error_code=None if healthy else "MEDUSA_UNHEALTHY")
        return HealthResult(component, True)

    async def check_all(
        self, ctx: ProvisioningContext, medusa_ref: ExternalRef | None = None
    ) -> list[HealthResult]:
        await _maybe_fail(self.state, self.failure_step, "health_check")
        return [
            await self.check_component("keygate", ctx, medusa_ref),
            await self.check_component("convoy", ctx, medusa_ref),
            await self.check_component("n8n", ctx, medusa_ref),
            await self.check_component("medusa", ctx, medusa_ref),
        ]


class FakeTraefik:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def upsert_route(
        self, *, tenant_slug: str, channel: str, source_url: str, route_name: str
    ) -> None:
        await _maybe_fail(self.state, self.failure_step, "traefik_route")
        self.state.traefik_routes[route_name] = {
            "tenant_slug": tenant_slug,
            "channel": channel,
            "source_url": source_url,
            "public_path": f"/webhooks/{tenant_slug}/{channel}",
        }

    async def delete_route(self, route_name: str) -> None:
        self.state.traefik_routes.pop(route_name, None)


@dataclass
class FakeStack:
    keygate: FakeKeygate
    convoy: FakeConvoy
    n8n: FakeN8n
    postgres_admin: FakePostgresAdmin
    docker_runtime: FakeDockerRuntime
    medusa: FakeMedusa
    secret_store: FakeSecretStore
    health_probe: FakeHealthProbe
    traefik: FakeTraefik
    state: FakeState


def build_fake_stack(failure_step: str = "", latency_seconds: float = 0.0) -> FakeStack:
    state = FakeState(latency_seconds=latency_seconds)
    docker_runtime = FakeDockerRuntime(state, failure_step)
    return FakeStack(
        keygate=FakeKeygate(state, failure_step),
        convoy=FakeConvoy(state, failure_step),
        n8n=FakeN8n(state, failure_step),
        postgres_admin=FakePostgresAdmin(state, failure_step),
        docker_runtime=docker_runtime,
        medusa=FakeMedusa(state, docker_runtime, failure_step),
        secret_store=FakeSecretStore(state, failure_step),
        health_probe=FakeHealthProbe(state, failure_step),
        traefik=FakeTraefik(state, failure_step),
        state=state,
    )
