from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import docker
import pytest
from sqlalchemy import select

from admin_api.core.errors import ConflictError, UnauthorizedError
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.provisioning import SecretReference, TenantResource
from admin_api.integrations.docker_runtime import DockerRuntime
from admin_api.integrations.fakes import build_fake_stack
from admin_api.integrations.protocols import ContainerSpec, IntegrationError
from admin_api.services.notifications import gateway, lifecycle
from admin_api.services.notifications.enablement import enable_notifications
from admin_api.services.provisioning.orchestrator import ProvisioningFailed
from admin_api.services.provisioning.rollback import cleanup_attempt
from tests.helpers import intake_tenant, run_attempt, sync_ingress_routes


async def _provision(session, stack, settings, name: str = "Cliente Demo"):
    result = await intake_tenant(session, name=name)
    await run_attempt(session, attempt_id=result.attempt.id, stack=stack, settings=settings)
    return result


async def _registrations(session) -> list[NotificationTenant]:
    return list((await session.execute(select(NotificationTenant))).scalars().all())


async def test_provisioning_registers_the_tenant(db_session, fake_stack, settings) -> None:
    result = await _provision(db_session, fake_stack, settings)
    (container,) = fake_stack.state.containers.values()
    assert container.environment["NOTIFICATIONS_GATEWAY_URL"].endswith("/internal/notifications")
    assert container.environment["CHANNEL_GATEWAY_URL"] == "http://channel-gateway:8000"
    assert "TRACKING_LINK_SECRET" in container.secret_environment
    [rule] = [value for key, value in container.labels.items() if key.endswith(".rule")]
    assert "!PathRegexp(`(?i)^/(internal|public|panel)(/|$)`)" in rule
    assert container.environment["MERCHANT_NAME"] == result.tenant.name
    assert container.environment["TENANT_SLUG"] == result.tenant.slug
    assert container.environment["TENANT_ID"] == str(result.tenant.id)
    assert fake_stack.state.tracking_routes == {
        result.tenant.slug: f"http://{container.name}:9000"
    }
    assert not any("novu" in key.lower() for key in {**container.environment, **container.secret_environment})
    reference = container.secret_environment["NOTIFICATIONS_GATEWAY_TOKEN"].store_reference
    token = await fake_stack.secret_store.read(reference)
    tenant = await gateway.authenticate(db_session, token)
    assert tenant.tenant_id == result.tenant.id

    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )
    await lifecycle.register_tenant(db_session, tenant_id=result.tenant.id, token=token)
    assert len(await _registrations(db_session)) == 1


async def test_rollback_removes_registration_and_credentials(db_session, settings) -> None:
    stack = build_fake_stack("health_check")
    result = await intake_tenant(db_session)
    with pytest.raises(ProvisioningFailed):
        await run_attempt(db_session, attempt_id=result.attempt.id, stack=stack, settings=settings)
    assert len(await _registrations(db_session)) == 1
    own, other = f"{result.tenant.id}-email", "other-tenant-email"
    stack.state.novu_integrations = {own: {}, other: {}}

    stack.novu.failure_step = "novu_delete"
    assert await cleanup_attempt(db_session, attempt_id=result.attempt.id, stack=stack) is False
    assert await _registrations(db_session) == []
    stack.novu.failure_step = ""
    assert await cleanup_attempt(db_session, attempt_id=result.attempt.id, stack=stack) is True
    assert set(stack.state.novu_integrations) == {other}
    assert stack.state.tracking_routes == {}


async def test_suspension_keeps_credentials_and_is_idempotent(
    db_session, fake_stack, settings
) -> None:
    result = await _provision(db_session, fake_stack, settings)
    fake_stack.state.novu_integrations[f"{result.tenant.id}-email"] = {}
    row = (await _registrations(db_session))[0]

    async def check(occurred_at: datetime) -> None:
        token = await fake_stack.secret_store.read("notifications_gateway_token")
        (await gateway.authenticate(db_session, token)).ensure_can_send(occurred_at)

    before = datetime.now(UTC) - timedelta(seconds=1)
    await check(before)
    await lifecycle.suspend_tenant(db_session, tenant_id=result.tenant.id)
    first = row.suspended_at
    await lifecycle.suspend_tenant(db_session, tenant_id=result.tenant.id)
    assert row.suspended_at == first
    with pytest.raises(ConflictError):
        await check(datetime.now(UTC))
    await lifecycle.reactivate_tenant(db_session, tenant_id=result.tenant.id)
    reactivated = row.reactivated_at
    await lifecycle.reactivate_tenant(db_session, tenant_id=result.tenant.id)
    assert row.reactivated_at == reactivated
    with pytest.raises(ConflictError):
        await check(before)
    await check(datetime.now(UTC) + timedelta(seconds=1))
    assert fake_stack.state.novu_integrations


async def test_suspension_removes_the_tracking_route(
    db_session, session_factory, fake_stack, settings
) -> None:
    result = await _provision(db_session, fake_stack, settings)
    routes = fake_stack.state.tracking_routes
    for change, published in (
        (lifecycle.suspend_tenant, False), (lifecycle.reactivate_tenant, True),
    ):
        await change(db_session, tenant_id=result.tenant.id)
        await db_session.commit()
        await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
        assert (result.tenant.slug in routes) is published
    await lifecycle.unregister_tenant(
        db_session, tenant_id=result.tenant.id, novu=fake_stack.novu
    )
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert routes == {}


async def _make_legacy(session, stack) -> None:
    """Leave the tenants as they were before notifications existed."""
    for row in await _registrations(session):
        await session.delete(row)
    for model, condition in (
        (TenantResource, TenantResource.resource_type == "notifications"),
        (
            SecretReference,
            SecretReference.secret_name.in_(["notifications_gateway_token", "tracking_link_secret"]),
        ),
    ):
        for item in (await session.execute(select(model).where(condition))).scalars().all():
            await session.delete(item)
    await session.commit()
    for name, spec in list(stack.state.containers.items()):
        stack.state.containers[name] = ContainerSpec(name=spec.name, image="legacy")


async def test_enablement_is_idempotent(db_session, fake_stack, settings) -> None:
    for name in ("Uno", "Dos"):
        await _provision(db_session, fake_stack, settings, name)
    await _make_legacy(db_session, fake_stack)
    summary = await enable_notifications(db_session, stack=fake_stack, settings=settings)
    assert (len(summary.enabled), summary.skipped, summary.failed) == (2, {}, {})
    assert len(await _registrations(db_session)) == 2
    assert {spec.image for spec in fake_stack.state.containers.values()} == {settings.medusa_image}
    assert len(fake_stack.state.containers) == 2
    again = await enable_notifications(db_session, stack=fake_stack, settings=settings)
    assert again.enabled == []


async def test_enablement_restores_the_container_and_stops(
    db_session, fake_stack, settings
) -> None:
    for name in ("Uno", "Dos"):
        await _provision(db_session, fake_stack, settings, name)
    await _make_legacy(db_session, fake_stack)
    fake_stack.medusa.failure_step = "medusa_bootstrap"
    summary = await enable_notifications(db_session, stack=fake_stack, settings=settings)
    assert (summary.enabled, len(summary.failed)) == ([], 1)
    assert [spec.image for spec in fake_stack.state.containers.values()] == ["legacy", "legacy"]
    fake_stack.medusa.failure_step = ""
    summary = await enable_notifications(db_session, stack=fake_stack, settings=settings)
    assert len(summary.enabled) == 2


async def test_unreadable_secret_never_touches_the_container(
    db_session, fake_stack, settings, monkeypatch
) -> None:
    for name in ("Uno", "Dos"):
        await _provision(db_session, fake_stack, settings, name)
    await _make_legacy(db_session, fake_stack)
    read = fake_stack.secret_store.read

    async def unreadable(reference: str) -> str:
        if reference == "tenant_db_password":
            raise IntegrationError("SECRET_READ_UNAVAILABLE", "x")
        return await read(reference)

    monkeypatch.setattr(fake_stack.secret_store, "read", unreadable)
    summary = await enable_notifications(db_session, stack=fake_stack, settings=settings)
    assert set(summary.skipped.values()) == {"SECRET_READ_UNAVAILABLE"}
    assert len(summary.skipped) == 2
    assert {spec.image for spec in fake_stack.state.containers.values()} == {"legacy"}
    with pytest.raises(UnauthorizedError):
        await gateway.authenticate(db_session, "anything")


class _Containers:
    def __init__(self) -> None:
        self.items: dict[str, SimpleNamespace] = {}
        self.fail = False

    def get(self, name: str):
        if name not in self.items:
            raise docker.errors.NotFound("missing")
        return self.items[name]

    def add(self, name: str, image: str) -> SimpleNamespace:
        item = SimpleNamespace(name=name, image=image, status="running")

        def rename(new: str) -> None:
            self.items[new] = self.items.pop(item.name)
            item.name = new

        item.rename = rename
        item.remove = lambda force=False: self.items.pop(item.name)
        item.stop = lambda: setattr(item, "status", "exited")
        item.start = lambda: setattr(item, "status", "running")
        self.items[name] = item
        return item

    def run(self, image: str, *, name: str, **_kwargs):
        if self.fail:
            raise docker.errors.APIError("no image")
        return self.add(name, image)

    def view(self) -> dict[str, tuple[str, str]]:
        return {name: (item.image, item.status) for name, item in self.items.items()}


async def test_docker_replacement_keeps_the_previous_container(monkeypatch) -> None:
    containers = _Containers()
    client = SimpleNamespace(containers=containers, networks=SimpleNamespace(get=lambda _n: None))
    monkeypatch.setattr(docker, "from_env", lambda: client)
    runtime = DockerRuntime(secret_store=None)
    spec = ContainerSpec(name="m", image="new")
    containers.add("m", "old")

    containers.fail = True
    with pytest.raises(IntegrationError):
        await runtime.replace_container(spec)
    assert containers.view() == {"m-previous": ("old", "exited")}
    await runtime.restore_previous("m")
    assert containers.view() == {"m": ("old", "running")}

    containers.fail = False
    await runtime.replace_container(spec)
    # A second run after an interruption still keeps the known good container.
    await runtime.replace_container(spec)
    assert containers.view() == {"m": ("new", "running"), "m-previous": ("old", "exited")}
    await runtime.confirm_replacement("m")
    assert containers.view() == {"m": ("new", "running")}
    await runtime.restore_previous("m")
    assert containers.view() == {"m": ("new", "running")}
