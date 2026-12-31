from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import PanelUserRole
from admin_api.integrations.n8n import credential_name, workflow_name
from admin_api.integrations.novu import NovuOutcome, NovuTrigger, SavedIntegration
from admin_api.integrations.protocols import (
    ContainerSpec,
    ExternalRef,
    HealthResult,
    IntegrationError,
    LicenseResult,
    LicenseState,
    PlanInfo,
    ProvisioningContext,
    RecordList,
    SecretRef,
    UserResult,
    UserSpec,
)


async def _maybe_fail(state: FakeState, failure_step: str, step: str) -> None:
    if state.latency_seconds:
        await asyncio.sleep(state.latency_seconds)
    if step in state.failures or (failure_step and failure_step == step):
        raise IntegrationError("PROVISIONING_STEP_FAILED", f"Injected failure at {step}")


@dataclass
class FakeState:
    latency_seconds: float = 0.0
    # Steps that fail now. A test removes one to simulate the recovery of the service.
    failures: set[str] = field(default_factory=set)
    plans: dict[str, int | None] = field(default_factory=lambda: {"starter": 2, "pro": 5})
    paused_endpoints: set[str] = field(default_factory=set)
    inactive_workflows: set[str] = field(default_factory=set)
    suspended_instances: set[str] = field(default_factory=set)
    merchant_names: dict[str, str] = field(default_factory=dict)
    customers: dict[str, str] = field(default_factory=dict)
    licenses: dict[str, dict[str, Any]] = field(default_factory=dict)
    # One project for every tenant, as in the real services. The objects are by name.
    convoy: dict[str, Any] = field(
        default_factory=lambda: {
            "id": "convoy-project-shared",
            "subscriptions": {},
            "sources": {},
            "endpoints": {},
            "verified_sources": set(),
            "events": [],
            "event_deliveries": [],
        }
    )
    n8n: dict[str, dict[str, str]] = field(
        default_factory=lambda: {"workflows": {}, "credentials": {}}
    )
    databases: dict[str, str] = field(default_factory=dict)
    roles: set[str] = field(default_factory=set)
    containers: dict[str, ContainerSpec] = field(default_factory=dict)
    medusa_users: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    medusa_orders: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    medusa_order_alerts: list[dict[str, Any]] = field(default_factory=list)
    medusa_order_state_catalogs: dict[str, list[dict[str, Any]]] = field(
        default_factory=dict
    )
    medusa_order_history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    medusa_ingestion_failures: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # These by instance and channel.
    channel_orders: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    open_channel_orders: dict[tuple[str, str], int] = field(default_factory=dict)
    rejected_credentials: list[tuple[str, str]] = field(default_factory=list)
    secrets: dict[str, tuple[str, int]] = field(default_factory=dict)
    traefik_routes: dict[str, dict[str, Any]] = field(default_factory=dict)
    tracking_routes: dict[str, str] = field(default_factory=dict)
    user_panel_routes: dict[str, str] = field(default_factory=dict)
    novu_triggers: dict[str, NovuTrigger] = field(default_factory=dict)
    novu_outcomes: dict[str, NovuOutcome] = field(default_factory=dict)
    novu_online: set[str] = field(default_factory=set)
    novu_integrations: dict[str, dict[str, Any]] = field(default_factory=dict)
    novu_telegram_chats: dict[str, tuple[str, str]] = field(default_factory=dict)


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
        key = f"{ctx.tenant_id}:{ctx.plan_code}"
        found = self.state.licenses.get(key)
        if found is not None and found["status"] == "revoked":
            self.state.licenses[f"{key}:{found['id']}"] = self.state.licenses.pop(key)
        if key not in self.state.licenses:
            self.state.licenses[key] = {
                "id": f"kg-license-{uuid.uuid4().hex[:12]}",
                "license_key": f"fake-license-{uuid.uuid4().hex}",
                "plan_code": ctx.plan_code,
                "status": "active",
            }
        license_data = self.state.licenses[key]
        return LicenseResult(
            ExternalRef(license_data["id"], {"plan_code": ctx.plan_code}),
            license_data["license_key"],
        )

    def _license(self, license_ref: ExternalRef) -> dict[str, Any] | None:
        return next(
            (
                item
                for item in self.state.licenses.values()
                if item["id"] == license_ref.external_id
            ),
            None,
        )

    def _existing_license(self, license_ref: ExternalRef) -> dict[str, Any]:
        found = self._license(license_ref)
        if found is None:
            raise IntegrationError("KEYGATE_LICENSE_NOT_FOUND", "The license is not in Keygate")
        return found

    async def list_plans(self) -> list[PlanInfo]:
        await _maybe_fail(self.state, self.failure_step, "keygate_plan")
        return [
            PlanInfo(code, f"kg-plan-{code}", limit) for code, limit in self.state.plans.items()
        ]

    async def get_plan(self, plan_code: str) -> PlanInfo:
        await _maybe_fail(self.state, self.failure_step, "keygate_plan")
        if plan_code not in self.state.plans:
            raise IntegrationError("KEYGATE_PLAN_NOT_FOUND", f"Keygate has no plan {plan_code}")
        return PlanInfo(plan_code, f"kg-plan-{plan_code}", self.state.plans[plan_code])

    async def get_license(self, license_ref: ExternalRef) -> LicenseState | None:
        await _maybe_fail(self.state, self.failure_step, "keygate_read")
        found = self._license(license_ref)
        if found is None:
            return None
        return LicenseState(
            status=found["status"],
            plan_code=found["plan_code"],
            max_sources=self.state.plans.get(found["plan_code"]),
            usable=found["status"] == "active",
        )

    async def suspend_license(self, license_ref: ExternalRef) -> None:
        await _maybe_fail(self.state, self.failure_step, "keygate_suspend")
        found = self._existing_license(license_ref)
        if found["status"] == "active":
            found["status"] = "suspended"

    async def reinstate_license(self, license_ref: ExternalRef) -> None:
        await _maybe_fail(self.state, self.failure_step, "keygate_reinstate")
        found = self._existing_license(license_ref)
        if found["status"] == "revoked":
            raise IntegrationError("KEYGATE_LICENSE_REVOKED", "The license is revoked")
        if found["status"] not in {"active", "suspended"}:
            raise IntegrationError("KEYGATE_LICENSE_NOT_USABLE", "The license is not usable")
        found["status"] = "active"

    async def change_plan(self, license_ref: ExternalRef, plan: PlanInfo) -> None:
        await _maybe_fail(self.state, self.failure_step, "keygate_change_plan")
        self._existing_license(license_ref)["plan_code"] = plan.code

    async def revoke_license(self, license_ref: ExternalRef) -> None:
        found = self._license(license_ref)
        if found is not None:
            found["status"] = "revoked"

    async def delete_customer(self, customer_ref: ExternalRef) -> None:
        for key, value in list(self.state.customers.items()):
            if value == customer_ref.external_id:
                self.state.customers.pop(key, None)

    async def health(self) -> HealthResult:
        return HealthResult("keygate", True)


def _named(objects: dict[str, str], name: str, prefix: str) -> str:
    return objects.setdefault(name, f"{prefix}-{uuid.uuid4().hex[:12]}")


class FakeConvoy:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def ensure_project(self) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "convoy_project")
        return ExternalRef(self.state.convoy["id"])

    async def ensure_endpoint(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        webhook_url: str,
        endpoint_secret: str,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "convoy_endpoint")
        name = f"{ctx.slug}-{channel.value}-endpoint"
        return ExternalRef(
            _named(self.state.convoy["endpoints"], name, "convoy-endpoint"),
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
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, f"convoy_source:{channel.value}")
        name = f"{ctx.slug}-{channel.value}-source"
        source_id = _named(self.state.convoy["sources"], name, "convoy-source")
        if hmac_secret:
            self.state.convoy["verified_sources"].add(source_id)
        return ExternalRef(
            source_id,
            {
                "channel": channel.value,
                "url": f"http://convoy:5005/ingest/{source_id}",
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
    ) -> None:
        if source_id not in self.state.convoy["sources"].values():
            raise IntegrationError("CONVOY_SOURCE_NOT_FOUND", "Convoy source missing")
        self.state.convoy["verified_sources"].add(source_id)

    async def ensure_subscription(
        self,
        project_ref: ExternalRef,
        source_ref: ExternalRef,
        endpoint_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        retry_policy: dict[str, Any] | None = None,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, f"convoy_source:{channel.value}")
        name = f"{ctx.slug}-{channel.value}-subscription"
        return ExternalRef(
            _named(self.state.convoy["subscriptions"], name, "convoy-subscription")
        )

    async def list_events(
        self, project_id: str, *, source_id: str, params: dict[str, Any] | None = None
    ) -> RecordList:
        return RecordList(e for e in self.state.convoy["events"] if e["source_id"] == source_id)

    async def list_event_deliveries(
        self, project_id: str, *, endpoint_id: str, params: dict[str, Any] | None = None
    ) -> RecordList:
        deliveries = self.state.convoy["event_deliveries"]
        return RecordList(d for d in deliveries if d["endpoint_id"] == endpoint_id)

    async def _existing_endpoint(self, endpoint_id: str, step: str) -> None:
        await _maybe_fail(self.state, self.failure_step, step)
        if endpoint_id not in self.state.convoy["endpoints"].values():
            raise IntegrationError("CONVOY_ENDPOINT_NOT_FOUND", "The Convoy endpoint is missing")

    async def pause_endpoint(self, project_ref: ExternalRef, endpoint_id: str) -> None:
        await self._existing_endpoint(endpoint_id, "convoy_pause")
        self.state.paused_endpoints.add(endpoint_id)

    async def activate_endpoint(self, project_ref: ExternalRef, endpoint_id: str) -> None:
        await self._existing_endpoint(endpoint_id, "convoy_activate")
        self.state.paused_endpoints.discard(endpoint_id)

    async def delete_tenant(self, project_ref: ExternalRef, slug: str) -> None:
        for channel in Channel:
            self._delete(slug, channel)

    async def delete_channel(self, project_ref: ExternalRef, slug: str, channel: Channel) -> None:
        await _maybe_fail(self.state, self.failure_step, "convoy_delete")
        self._delete(slug, channel)

    def _delete(self, slug: str, channel: Channel) -> None:
        for kind in ("subscription", "source", "endpoint"):
            self.state.convoy[f"{kind}s"].pop(f"{slug}-{channel.value}-{kind}", None)

    async def health(self) -> HealthResult:
        return HealthResult("convoy", True)


class FakeN8n:
    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def ensure_credential(
        self, ctx: ProvisioningContext, *, header_name: str, token: str
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "n8n_credential")
        name = credential_name(ctx.slug)
        return ExternalRef(
            _named(self.state.n8n["credentials"], name, "n8n-credential"), {"name": name}
        )

    async def ensure_workflow(
        self,
        channel: Channel,
        ctx: ProvisioningContext,
        *,
        profile: Any,
        credential_ref: ExternalRef | None = None,
        parameters: dict[str, str] | None = None,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, f"n8n_workflow:{channel.value}")
        workflow_id = _named(
            self.state.n8n["workflows"], workflow_name(ctx.slug, channel), "n8n-workflow"
        )
        # As in the real adapter, saving a workflow also activates it.
        self.state.inactive_workflows.discard(workflow_id)
        return ExternalRef(
            workflow_id,
            {
                "channel": channel.value,
                "webhook_path": f"webhooks/{ctx.slug}/{channel.value}",
                "credential_id": credential_ref.external_id if credential_ref else None,
                "template_version": "fake-v1",
                "mapping_version": profile.mapping_version,
            },
        )

    async def activate_workflow(self, workflow_ref: ExternalRef) -> None:
        await _maybe_fail(self.state, self.failure_step, "n8n_activate")
        self.state.inactive_workflows.discard(workflow_ref.external_id)

    async def deactivate_workflow(self, workflow_ref: ExternalRef) -> None:
        await _maybe_fail(self.state, self.failure_step, "n8n_deactivate")
        self.state.inactive_workflows.add(workflow_ref.external_id)

    async def delete_tenant(self, slug: str) -> None:
        for channel in Channel:
            self.state.n8n["workflows"].pop(workflow_name(slug, channel), None)
        self.state.n8n["credentials"].pop(credential_name(slug), None)

    async def delete_channel(self, slug: str, channel: Channel) -> None:
        await _maybe_fail(self.state, self.failure_step, "n8n_delete")
        self.state.n8n["workflows"].pop(workflow_name(slug, channel), None)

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

    async def replace_container(self, spec: ContainerSpec) -> ExternalRef:
        if spec.name in self.state.containers:
            self.state.containers[f"{spec.name}-previous"] = self.state.containers.pop(spec.name)
        return await self.ensure_container(spec)

    async def confirm_replacement(self, name: str) -> None:
        self.state.containers.pop(f"{name}-previous", None)

    async def restore_previous(self, name: str) -> None:
        previous = self.state.containers.pop(f"{name}-previous", None)
        if previous is not None:
            self.state.containers[name] = previous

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
        replace_existing: bool = False,
    ) -> ExternalRef:
        await _maybe_fail(self.state, self.failure_step, "medusa_instance")
        if replace_existing:
            ref = await self.docker_runtime.replace_container(runtime_spec)
        else:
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
        results: list[UserResult] = []
        for user in users:
            email = str(user.email).lower()
            stored = self._panel_users(instance_ref)
            saved = next((item for item in stored if item["email"] == email), None)
            if saved is None or saved["revoked_at"]:
                saved = await self.create_panel_user(instance_ref, email, user.role, "initial")
            results.append(UserResult(external_id=saved["id"], email=email, role=user.role))
        return results

    async def delete_initial_users(self, instance_ref: ExternalRef, user_ids: list[str]) -> None:
        for user in self._panel_users(instance_ref):
            if user["id"] in user_ids:
                user.update(status="revoked", revoked_at=datetime.now(UTC).isoformat())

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

    def _panel_users(self, instance_ref: ExternalRef) -> list[dict[str, Any]]:
        tenant_id = self._instances.get(instance_ref.external_id)
        if tenant_id is None:
            raise IntegrationError("MEDUSA_UNAVAILABLE", "Unknown Medusa instance", transient=True)
        return self.state.medusa_users[tenant_id]

    def _current_user(self, instance_ref: ExternalRef, user_id: str) -> dict[str, Any]:
        for user in self._panel_users(instance_ref):
            if user["id"] == user_id and user["revoked_at"] is None:
                return user
        raise IntegrationError("PANEL_USER_NOT_FOUND", "The user does not exist")

    @staticmethod
    def _view(user: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in user.items() if key != "password"}

    async def list_panel_users(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> list[dict[str, Any]]:
        await _maybe_fail(self.state, self.failure_step, "medusa_users")
        return [self._view(user) for user in self._panel_users(instance_ref)]

    async def create_panel_user(
        self,
        instance_ref: ExternalRef,
        email: str,
        role: PanelUserRole,
        password: str,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        users = self._panel_users(instance_ref)
        current = [user for user in users if user["revoked_at"] is None]
        if any(user["email"] == email for user in current):
            raise IntegrationError("USER_ALREADY_EXISTS", "There is a user with this email")
        if len(current) >= 3:
            raise IntegrationError("MAX_USERS_REACHED", "The tenant has no room for more users")
        now = datetime.now(UTC)
        user = next((item for item in users if item["email"] == email), None)
        if user is None:
            user = {"id": str(uuid.uuid4()), "email": email, "created_at": now.isoformat()}
            users.append(user)
        user.update(role=role.value, revoked_at=None)
        return self._reset_password(user, password)

    def _reset_password(self, user: dict[str, Any], password: str) -> dict[str, Any]:
        expires_at = (datetime.now(UTC) + timedelta(days=7)).isoformat()
        user.update(password=password, status="pending", password_expires_at=expires_at)
        return self._view(user)

    async def change_panel_user_role(
        self,
        instance_ref: ExternalRef,
        user_id: str,
        role: PanelUserRole,
        expected_role: PanelUserRole,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        user = self._current_user(instance_ref, user_id)
        if user["role"] not in {role.value, expected_role.value}:
            raise IntegrationError("STALE_DATA", "The role changed meanwhile")
        user["role"] = role.value
        return self._view(user)

    async def revoke_panel_user(
        self, instance_ref: ExternalRef, user_id: str, *, internal_token: str | None = None
    ) -> None:
        if all(user["id"] != user_id for user in self._panel_users(instance_ref)):
            raise IntegrationError("PANEL_USER_NOT_FOUND", "The user does not exist")
        await self.delete_initial_users(instance_ref, [user_id])

    async def set_temporary_password(
        self,
        instance_ref: ExternalRef,
        user_id: str,
        password: str,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        return self._reset_password(self._current_user(instance_ref, user_id), password)

    async def set_merchant_name(
        self, instance_ref: ExternalRef, name: str, *, internal_token: str | None = None
    ) -> None:
        await _maybe_fail(self.state, self.failure_step, "merchant_name")
        self.state.merchant_names[instance_ref.external_id] = name

    async def is_suspended(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> bool:
        await _maybe_fail(self.state, self.failure_step, "medusa_access")
        return instance_ref.external_id in self.state.suspended_instances

    async def set_suspended(
        self, instance_ref: ExternalRef, suspended: bool, *, internal_token: str | None = None
    ) -> None:
        await _maybe_fail(self.state, self.failure_step, "medusa_access")
        if suspended:
            self.state.suspended_instances.add(instance_ref.external_id)
        else:
            self.state.suspended_instances.discard(instance_ref.external_id)

    async def report_ingestion_failure(
        self,
        instance_ref: ExternalRef,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> None:
        tenant_id = self._instances.get(instance_ref.external_id)
        if tenant_id is None:
            raise IntegrationError("MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True)
        self.state.medusa_ingestion_failures.setdefault(tenant_id, []).append(payload)

    async def report_credentials_rejected(
        self, instance_ref: ExternalRef, channel: str, *, internal_token: str | None = None
    ) -> None:
        await _maybe_fail(self.state, self.failure_step, "medusa_credentials_rejected")
        self.state.rejected_credentials.append((instance_ref.external_id, channel))

    async def count_open_channel_orders(
        self, instance_ref: ExternalRef, channel: str, *, internal_token: str | None = None
    ) -> int:
        await _maybe_fail(self.state, self.failure_step, "medusa_open_orders")
        return self.state.open_channel_orders.get((instance_ref.external_id, channel), 0)

    async def compare_channel_orders(
        self,
        instance_ref: ExternalRef,
        channel: str,
        order_ids: list[str],
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        await _maybe_fail(self.state, self.failure_step, "medusa_compare_orders")
        orders = self.state.channel_orders.get((instance_ref.external_id, channel), [])
        return {
            "known": [order for order in orders if order["order_id"] in order_ids],
            "quiet": [order for order in orders if order.get("quiet_seconds")],
        }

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
        return sorted(alerts, key=lambda alert: str(alert["detected_at"]), reverse=True)[:limit]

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
                if actor.get("id") in {item["id"], item["email"]} and item["revoked_at"] is None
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

    async def upsert_gateway_route(
        self, *, tenant_slug: str, channel: str, events: Iterable[str], route_name: str
    ) -> None:
        await _maybe_fail(self.state, self.failure_step, "traefik_route")
        self.state.traefik_routes[route_name] = {
            "tenant_slug": tenant_slug,
            "channel": channel,
            "events": list(events),
        }

    async def delete_route(self, route_name: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "traefik_delete")
        self.state.traefik_routes.pop(route_name, None)

    async def upsert_tracking_page_route(self) -> None:
        return None

    async def upsert_tracking_route(self, *, tenant_slug: str, upstream_url: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "tracking_route")
        self.state.tracking_routes[tenant_slug] = upstream_url

    async def delete_tracking_route(self, tenant_slug: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "tracking_delete")
        self.state.tracking_routes.pop(tenant_slug, None)

    async def upsert_user_panel_route(self, *, tenant_slug: str, upstream_url: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "user_panel_route")
        self.state.user_panel_routes[tenant_slug] = upstream_url

    async def delete_user_panel_route(self, tenant_slug: str) -> None:
        await _maybe_fail(self.state, self.failure_step, "user_panel_delete")
        self.state.user_panel_routes.pop(tenant_slug, None)


class FakeNovu:
    """In-memory Novu. A repeated transaction is accepted and not sent again."""

    configured = True

    def __init__(self, state: FakeState, failure_step: str = "") -> None:
        self.state = state
        self.failure_step = failure_step

    async def trigger(self, notification: NovuTrigger) -> None:
        await _maybe_fail(self.state, self.failure_step, "novu_trigger")
        self.state.novu_triggers.setdefault(notification.transaction_id, notification)

    async def get_outcome(self, transaction_id: str) -> NovuOutcome | None:
        if transaction_id in self.state.novu_outcomes:
            return self.state.novu_outcomes[transaction_id]
        trigger = self.state.novu_triggers.get(transaction_id)
        return NovuOutcome(trigger.subscriber_id, "sent") if trigger else None

    async def is_online(self, subscriber_id: str) -> bool:
        return subscriber_id in self.state.novu_online

    async def create_inbox_token(
        self, *, subscriber_id: str, tenant_id: str, expires_in: int
    ) -> str:
        await _maybe_fail(self.state, self.failure_step, "novu_token")
        return f"fake-token|{subscriber_id}|{tenant_id}|{expires_in}"

    async def list_integrations(self) -> list[dict[str, Any]]:
        return list(self.state.novu_integrations.values())

    async def upsert_integration(
        self, *, identifier: str, provider: str, channel: str, credentials: dict[str, Any]
    ) -> SavedIntegration:
        await _maybe_fail(self.state, self.failure_step, "novu_save")
        created = identifier not in self.state.novu_integrations
        self.state.novu_integrations[identifier] = {
            "identifier": identifier,
            "providerId": provider,
            "channel": channel,
            "credentials": credentials,
        }
        return SavedIntegration(created)

    async def delete_integration(self, identifier: str) -> bool:
        await _maybe_fail(self.state, self.failure_step, "novu_delete")
        return self.state.novu_integrations.pop(identifier, None) is not None

    async def create_telegram_link(
        self, *, subscriber_id: str, integration_identifier: str, tenant_id: str
    ) -> str:
        self.state.novu_telegram_chats.pop(subscriber_id, None)
        return f"https://t.me/fake_bot?start={uuid.uuid4().hex}"

    async def is_telegram_linked(self, *, subscriber_id: str, integration_identifier: str) -> bool:
        linked = self.state.novu_telegram_chats.get(subscriber_id)
        return linked is not None and linked[0] == integration_identifier

    async def set_telegram_chat(
        self, *, subscriber_id: str, integration_identifier: str, tenant_id: str, chat_id: str
    ) -> None:
        self.state.novu_telegram_chats[subscriber_id] = (integration_identifier, chat_id)

    async def health(self) -> HealthResult:
        return HealthResult("novu", True)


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
    novu: FakeNovu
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
        novu=FakeNovu(state, failure_step),
        state=state,
    )
