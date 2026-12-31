"""What the worker does to connect and disconnect a channel, and what respects the connection."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from admin_api.domain.channels import Channel
from admin_api.domain.connections import ChannelConnection, ConnectionStatus
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.provisioning import AttemptStatus, CleanupStatus
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.channels.base import ChannelCredentialsRejected
from admin_api.integrations.channels.rappi import WEBHOOK_EVENTS
from admin_api.services.channels import runner
from admin_api.services.connections.connect import channel_clients
from admin_api.services.connections.credentials import get_connection
from admin_api.services.ingestion.channel_profiles import (
    PEDIDOSYA_FORMAT,
    RAPPI_FORMAT,
    TEST_FORMAT,
)
from admin_api.services.ingestion.reconciliation import (
    reconcile_tenant_ingestion,
    sync_tenant_routes,
)
from admin_api.services.ingestion.source_config import get_source_config
from admin_api.services.provisioning.intake import latest_attempt
from admin_api.services.provisioning.rollback import cleanup_attempt
from tests.channel_fakes import SECRET, WEBHOOK_SECRET, FakeChannels, connection_body
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    request_channel,
    run_channel_change,
    run_license_operation,
)

CONNECT = ["credentials", "n8n_workflow", "convoy_objects", "source_config", "ingress_route",
           "channel_registration"]
DISCONNECT = ["channel_registration", "ingress_route", "n8n_workflow", "convoy_objects",
              "source_config", "credentials"]


@pytest.fixture
def channels(monkeypatch) -> FakeChannels:
    return FakeChannels().install(monkeypatch)


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings, channels):
    return await active_tenant(
        db_session, client, fake_stack, settings, channels=["rappi", "pedidosya"]
    )


class Panel:
    """What an operator and the worker do with the channels of a tenant."""

    def __init__(self, client, tenant, engine, stack, settings) -> None:
        self.client, self.path = client, f"/admin/tenants/{tenant.id}"
        self._worker = (engine, stack, settings)

    async def request(self, method: str, path: str, status: int = 202, **options) -> dict:
        response = await self.client.request(
            method, f"{self.path}{path}", headers=ADMIN_HEADERS, **options
        )
        assert response.status_code == status, response.text
        return response.json()

    async def run(self, change: dict) -> str | None:
        engine, stack, settings = self._worker
        return await run_channel_change(engine, change["id"], stack, settings)

    async def change(self, change: dict) -> dict:
        found = await self.request("GET", "/channel-changes", 200)
        return next(item for item in found["items"] if item["id"] == change["id"])

    async def retry(self, change: dict) -> str | None:
        await self.request("POST", f"/channel-changes/{change['id']}/retry")
        return await self.run(change)

    async def see(self, channel: str) -> dict:
        return await self.request("GET", f"/channels/{channel}/connection", 200)

    async def ask_connect(self, channel: str = "rappi", **changes) -> dict:
        expected = (await self.see(channel))["configured_at"]
        body = connection_body(channel, expected_configured_at=expected, **changes)
        return await self.request("PUT", f"/channels/{channel}/connection", json=body)

    async def connect(self, channel: str = "rappi", **changes) -> dict:
        assert await self.run(await self.ask_connect(channel, **changes)) == "succeeded"
        return await self.see(channel)

    async def ask_disconnect(self, channel: str = "rappi") -> dict:
        return await self.request("DELETE", f"/channels/{channel}/connection")


@pytest.fixture
def panel(client, tenant, engine, fake_stack, settings) -> Panel:
    return Panel(client, tenant, engine, fake_stack, settings)


@pytest.fixture
def steps(monkeypatch):
    """The steps that begin. One in `steps.failing` fails each time."""

    class Steps(list):
        failing: str | None = None

    seen = Steps()

    def watched(action):
        async def run(session, *, begin, **options) -> None:
            def begin_or_fail(step) -> None:
                begin(step)
                seen.append(step.value)
                if step.value == seen.failing:
                    raise runner.IntegrationError("SERVICE_DOWN", "x")

            await action(session, begin=begin_or_fail, **options)

        return run

    for name, action in list(runner._ACTIONS.items()):
        monkeypatch.setitem(runner._ACTIONS, name, watched(action))
    return seen


async def stored(session, tenant, channel: Channel):
    """Without what the session of the test already read."""
    for row in [row for row in session if row is not tenant]:
        session.expunge(row)
    config = await get_source_config(session, tenant.id, channel)
    connection = await get_connection(session, tenant.id, channel)
    return config, connection


def unused_secrets(stack, *references: str | None) -> list[str]:
    return [reference for reference in references if reference in stack.state.secrets]


async def test_each_channel_ends_in_its_own_format(
    panel, tenant, db_session, fake_stack, channels, steps
) -> None:
    read = fake_stack.secret_store.read
    for channel, version in (
        (Channel.RAPPI, RAPPI_FORMAT), (Channel.PEDIDOSYA, PEDIDOSYA_FORMAT),
    ):
        steps.clear()
        await panel.connect(channel.value)
        assert steps == CONNECT
        config, connection = await stored(db_session, tenant, channel)
        assert config.verifier_profile_version == version
        assert (config.status, connection.status) == (
            SourceConfigStatus.CONFIGURED, ConnectionStatus.CONNECTED,
        )
        notices = json.loads(await read(connection.webhook_secrets_ref))
        source = await read(config.hmac_secret_ref)
        if channel == Channel.RAPPI:
            assert set(notices) == set(WEBHOOK_EVENTS)
            assert source not in notices.values() and source != "rappi-secret"
            assert channels.notices["rappi-1"] == {
                event: f"{config.public_url}/{path}" for event, path in WEBHOOK_EVENTS.items()
            }
        else:
            assert notices == {"order": WEBHOOK_SECRET} and source == WEBHOOK_SECRET
        route = fake_stack.state.traefik_routes[f"webhook-{tenant.slug}-{channel.value}"]
        # Only Rappi has one address for each event.
        events = list(WEBHOOK_EVENTS.values()) if channel == Channel.RAPPI else None
        assert route.get("events") == events


@pytest.mark.parametrize("channel", ["rappi", "pedidosya"])
async def test_every_step_can_be_repeated(
    panel, tenant, db_session, fake_stack, channels, steps, channel
) -> None:
    change = await panel.ask_connect(channel)
    for step in CONNECT:
        steps.failing = step
        run = panel.run if step == CONNECT[0] else panel.retry
        assert await run(change) == "incomplete"
        seen = await panel.change(change)
        assert (seen["failed_step"], seen["error_code"]) == (step, "SERVICE_DOWN")
        assert (await panel.see(channel))["status"] == "connecting"
    steps.failing = None
    assert await panel.retry(change) == "succeeded"
    assert (await panel.see(channel))["status"] == "connected"
    config, connection = await stored(db_session, tenant, Channel(channel))
    names = [name for name in fake_stack.state.secrets if str(tenant.id) in name]
    assert len(set(names)) == len(names)
    assert await fake_stack.secret_store.read(config.hmac_secret_ref)

    change = await panel.ask_disconnect(channel)
    for step in DISCONNECT:
        steps.failing = step
        run = panel.run if step == DISCONNECT[0] else panel.retry
        assert await run(change) == "incomplete", step
    steps.failing = None
    assert await panel.retry(change) == "succeeded"
    config, connection = await stored(db_session, tenant, Channel(channel))
    assert connection is None and config.verifier_profile_version == TEST_FORMAT


async def test_a_registration_cut_in_the_middle_keeps_what_the_channel_gave(
    panel, tenant, db_session, fake_stack, channels
) -> None:
    channels.failing_event = "ORDER_OTHER_EVENT"
    change = await panel.ask_connect()
    assert await panel.run(change) == "incomplete"
    seen = await panel.change(change)
    assert (seen["failed_step"], seen["error_code"]) == (
        "channel_registration", "CHANNEL_UNAVAILABLE",
    )
    _, connection = await stored(db_session, tenant, Channel.RAPPI)
    kept = json.loads(await fake_stack.secret_store.read(connection.webhook_secrets_ref))
    assert set(kept) == {"NEW_ORDER", "ORDER_EVENT_CANCEL"}
    channels.failing_event = None
    assert await panel.retry(change) == "succeeded"
    _, connection = await stored(db_session, tenant, Channel.RAPPI)
    now = json.loads(await fake_stack.secret_store.read(connection.webhook_secrets_ref))
    assert set(now) == set(WEBHOOK_EVENTS) and now["NEW_ORDER"] != kept["NEW_ORDER"]


async def test_another_attempt_with_other_data(panel, channels, steps) -> None:
    """The operator corrects the data instead of trying the same again."""
    steps.failing = "convoy_objects"
    first = await panel.ask_connect()
    assert await panel.run(first) == "incomplete"
    steps.failing = None
    seen = await panel.connect(store_id="rappi-2")
    assert (seen["status"], seen["store_id"]) == ("connected", "rappi-2")
    assert (await panel.change(first))["status"] == "cancelled"


async def test_another_environment_is_another_connection(
    panel, tenant, db_session, fake_stack, channels
) -> None:
    first = await panel.connect()
    _, connection = await stored(db_session, tenant, Channel.RAPPI)
    connection.reconciled_until = connection.checked_at
    await db_session.commit()
    second = await panel.connect(
        environment="production", store_id="rappi-9", client_secret="another-secret"
    )
    assert (second["environment"], second["store_id"]) == ("production", "rappi-9")
    assert second["configured_at"] != first["configured_at"]
    # Rappi no longer has the address in the previous store.
    assert set(channels.notices) == {"rappi-9"}
    _, connection = await stored(db_session, tenant, Channel.RAPPI)
    assert connection.reconciled_until is None
    values = await fake_stack.secret_store.read(connection.credentials_ref)
    assert "another-secret" in values and SECRET not in values
    secrets = [value for value, _ in fake_stack.state.secrets.values()]
    assert not [value for value in secrets if SECRET in value]


async def test_the_same_store_keeps_receiving_while_it_is_replaced(
    panel, tenant, db_session, fake_stack, channels
) -> None:
    await panel.connect()
    _, connection = await stored(db_session, tenant, Channel.RAPPI)
    before = await fake_stack.secret_store.read(connection.webhook_secrets_ref)
    await panel.ask_connect(client_secret="another-secret")
    config, connection = await stored(db_session, tenant, Channel.RAPPI)
    assert await fake_stack.secret_store.read(connection.webhook_secrets_ref) == before
    assert config.status == SourceConfigStatus.CONFIGURED
    assert f"webhook-{tenant.slug}-rappi" in fake_stack.state.traefik_routes
    assert ("unregister", "rappi-1") not in channels.calls


@pytest.mark.parametrize("channel", ["rappi", "pedidosya"])
async def test_disconnect(panel, tenant, db_session, fake_stack, channels, steps, channel) -> None:
    await panel.connect(channel)
    config, connection = await stored(db_session, tenant, Channel(channel))
    references = (
        config.hmac_secret_ref, connection.credentials_ref, connection.webhook_secrets_ref,
    )
    steps.clear()
    assert await panel.run(await panel.ask_disconnect(channel)) == "succeeded"
    assert steps == DISCONNECT and ("unregister", f"{channel}-1") in channels.calls
    config, connection = await stored(db_session, tenant, Channel(channel))
    assert connection is None and channels.notices == {}
    assert (config.verifier_profile_version, config.status, config.hmac_secret_ref) == (
        TEST_FORMAT, SourceConfigStatus.PENDING_CREDENTIALS, None,
    )
    assert unused_secrets(fake_stack, *references) == []
    assert f"webhook-{tenant.slug}-{channel}" not in fake_stack.state.traefik_routes
    # The test format works again with its own secret.
    await panel.request(
        "PUT", f"/channels/{channel}/source-config", 200, json={"hmac_secret": "of-the-tests"}
    )
    await stored(db_session, tenant, Channel(channel))
    await sync_tenant_routes(db_session, tenant_id=tenant.id, stack=fake_stack)
    assert f"webhook-{tenant.slug}-{channel}" in fake_stack.state.traefik_routes
    # And it can be connected again.
    assert (await panel.connect(channel))["status"] == "connected"


async def test_disconnect_with_a_channel_that_does_not_help(
    panel, tenant, db_session, channels
) -> None:
    await panel.connect()
    channels.down = True
    change = await panel.ask_disconnect()
    # It would go on sending orders: it is tried again.
    assert await panel.run(change) == "incomplete"
    assert (await panel.change(change))["failed_step"] == "channel_registration"
    channels.down = False
    channels.rejected.add(SECRET)
    # With rejected keys there is no way to tell it, and that cannot stop the operator.
    assert await panel.retry(change) == "succeeded"
    assert (await stored(db_session, tenant, Channel.RAPPI))[1] is None


async def test_remove_the_channel(panel, tenant, db_session, client, fake_stack, channels) -> None:
    await panel.connect()
    change = await request_channel(client, tenant, "remove", "rappi")
    assert await panel.run(change) == "succeeded"
    assert channels.notices == {}
    config, connection = await stored(db_session, tenant, Channel.RAPPI)
    assert config is connection is None
    assert not [name for name in fake_stack.state.secrets if name.endswith(":rappi")]


async def test_undo_a_tenant(panel, tenant, db_session, fake_stack, channels) -> None:
    await panel.connect()
    attempt = await latest_attempt(db_session, tenant.id)
    attempt.status, attempt.cleanup_status = AttemptStatus.FAILED, CleanupStatus.PENDING
    await db_session.commit()
    channels.down = True
    assert not await cleanup_attempt(db_session, attempt_id=attempt.id, stack=fake_stack)
    assert await get_connection(db_session, tenant.id, Channel.RAPPI) is not None
    channels.down = False
    assert await cleanup_attempt(db_session, attempt_id=attempt.id, stack=fake_stack)
    assert channels.notices == {}
    assert await db_session.scalar(select(ChannelConnection)) is None
    assert not [value for value, _ in fake_stack.state.secrets.values() if SECRET in value]


async def test_suspension_and_reactivation(
    panel, tenant, db_session, client, engine, fake_stack, channels
) -> None:
    before = await panel.connect()
    route = dict(fake_stack.state.traefik_routes[f"webhook-{tenant.slug}-rappi"])
    calls = len(channels.calls)
    for action, body in (("suspend", {"json": {"reason": "Impago"}}), ("reactivate", {})):
        operation = await panel.request("POST", f"/{action}", **body)
        await run_license_operation(engine, operation["operation_id"], fake_stack)
        assert await panel.see("rappi") == before
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.ACTIVE
    assert fake_stack.state.traefik_routes[f"webhook-{tenant.slug}-rappi"] == route
    assert len(channels.calls) == calls


async def test_the_reconciliation_keeps_the_format(
    panel, tenant, db_session, fake_stack, settings
) -> None:
    before = await panel.connect()
    await reconcile_tenant_ingestion(
        db_session, tenant_id=tenant.id, stack=fake_stack, settings=settings
    )
    config, _ = await stored(db_session, tenant, Channel.RAPPI)
    assert config.verifier_profile_version == RAPPI_FORMAT
    assert await panel.see("rappi") == before


async def test_a_disabled_channel_is_enabled_when_it_is_connected(
    panel, tenant, db_session
) -> None:
    config, _ = await stored(db_session, tenant, Channel.RAPPI)
    config.status = SourceConfigStatus.DISABLED
    await db_session.commit()
    await panel.connect()
    config, _ = await stored(db_session, tenant, Channel.RAPPI)
    assert config.status == SourceConfigStatus.CONFIGURED


async def test_rejected_keys_are_told_once_an_hour(
    panel, tenant, db_session, fake_stack, settings, channels
) -> None:
    await panel.connect()
    channels.rejected.add(SECRET)
    told = fake_stack.state.rejected_credentials
    async with channel_clients(settings, fake_stack.secret_store, fake_stack.medusa) as clients:

        async def use() -> None:
            with pytest.raises(ChannelCredentialsRejected):
                async with clients.open(db_session, tenant.id, Channel.RAPPI) as client:
                    await client.check_store()

        # The instance is down: the answer to the person does not change, and it is tried again.
        fake_stack.state.failures.add("medusa_credentials_rejected")
        await use()
        assert told == []
        fake_stack.state.failures.clear()
        await use()
        await use()
        assert [channel for _, channel in told] == ["rappi"]
        clients._told = {key: "another hour" for key in clients._told}
        await use()
        assert len(told) == 2
    detail = await panel.request("GET", "", 200)
    rappi = next(item for item in detail["channels"] if item["channel"] == "rappi")
    assert rappi["connection"]["status"] == "credentials_rejected"
    # Its orders go on.
    assert rappi["ingestion_status"] == "configured"
