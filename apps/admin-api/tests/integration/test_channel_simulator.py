"""The clients of the platform, with the simulator running next to them."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time

import httpx
import pytest
import uvicorn
from sqlalchemy import select

from admin_api.domain.channels import Channel
from admin_api.domain.connections import ConnectionEnvironment, ConnectionStatus
from admin_api.domain.tenant import Tenant
from admin_api.integrations.channels.base import ActionResult, ChannelAction, Credentials
from admin_api.integrations.channels.rappi import WEBHOOK_EVENTS
from admin_api.services.channels.changes import request_connect
from admin_api.services.connections.connect import ConnectionData
from admin_api.services.connections.credentials import ChannelClients, get_connection
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import intake_tenant, run_attempt, run_channel_change
from tests.node_helpers import ROOT

pytestmark = pytest.mark.integration


class NoLimits:
    async def take_rappi_list(self, client_id: str) -> None: ...

    async def take_pedidosya(self, client_id: str, *, recovery: bool) -> None: ...

    async def remember_rappi_list(self, client_id: str, store_id: str, order_ids) -> None: ...

    async def first_in(self, name: str, seconds: int) -> bool:
        return True


@pytest.fixture
def simulator(monkeypatch):
    monkeypatch.setattr(sys, "path", [*sys.path, str(ROOT / "apps/channel-simulator/src")])
    from channel_simulator.main import create_app
    from channel_simulator.state import State

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # Nobody listens there: the notices are lost at once.
    app = create_app(
        State(deliver_to="http://127.0.0.1:1", rappi_list_seconds=0, pedidosya_per_minute=0)
    )
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def local(settings, simulator):
    return settings.model_copy(
        update={
            "channel_sandbox_rappi_url": simulator,
            "channel_sandbox_pedidosya_url": simulator,
        }
    )


@pytest.fixture
async def tenant(db_session, fake_stack, settings) -> Tenant:
    result = await intake_tenant(
        db_session, name="Pizzeria", channels=["rappi", "pedidosya"], stack=fake_stack
    )
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )
    return result.tenant


async def _create_store(url: str, channel: Channel) -> ConnectionData:
    """What an operator copies from the page of the simulator."""
    async with httpx.AsyncClient(base_url=f"{url}/control") as client:
        answer = await client.post("/stores", json={"channel": channel.value})
        store, secret = answer.json(), None
        if channel == Channel.PEDIDOSYA:
            path = f"/stores/{store['store_id']}/webhook"
            secret = (await client.post(path, json={"url": "http://w.localhost"})).json()["secret"]
    return ConnectionData(
        environment=ConnectionEnvironment.SANDBOX,
        country=store["country"],
        store_id=store["store_id"],
        chain_id=store["chain_id"],
        credentials=Credentials(store["client_id"], store["client_secret"]),
        webhook_secret=secret,
    )


async def _connect(session, stack, settings, channel: Channel, slug: str = "pizzeria"):
    clients = ChannelClients(
        settings=settings, secret_store=stack.secret_store, limits=NoLimits()
    )
    tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))
    url = settings.channel_sandbox_rappi_url or settings.channel_sandbox_pedidosya_url
    data = await _create_store(url, channel)
    current = await get_connection(session, tenant.id, channel)
    change = await request_connect(
        session,
        tenant_id=tenant.id,
        channel=channel,
        data=data,
        expected_configured_at=current.configured_at if current else None,
        actor="operator",
        stack=stack,
        clients=clients,
    )
    assert await run_channel_change(session.bind, change.id, stack, settings) == "succeeded"
    connection = await get_connection(session, change.tenant_id, channel)
    await session.refresh(connection)
    assert connection.store_id == data.store_id
    return connection


async def _order(simulator: str, connection, **values) -> dict:
    async with httpx.AsyncClient(base_url=simulator) as client:
        body = {"channel": connection.channel.value, "store_id": connection.store_id, **values}
        response = await client.post("/control/orders", json=body)
        response.raise_for_status()
        return response.json()


async def test_rappi(db_session, fake_stack, local, simulator, tenant) -> None:
    connection = await _connect(db_session, fake_stack, local, Channel.RAPPI)
    assert connection.status == ConnectionStatus.CONNECTED
    secrets = await fake_stack.secret_store.read(connection.webhook_secrets_ref)
    assert all(event in secrets for event in WEBHOOK_EVENTS)
    accepted = (await _order(simulator, connection))["order_id"]
    rejected = (await _order(simulator, connection))["order_id"]
    clients = ChannelClients(
        settings=local, secret_store=fake_stack.secret_store, limits=NoLimits()
    )
    async with clients.open(db_session, tenant.id, Channel.RAPPI) as client:
        assert await client.get_status(accepted) == "SENT"
        assert len(await client.list_orders(None, None)) == 2
        for kind, order_id in (("accept", accepted), ("ready", accepted), ("reject", rejected)):
            action = ChannelAction(kind, order_id, "channel", minutes=10)
            assert await client.send(action) == ActionResult(True)
        assert await client.list_orders(None, None) == []
        # The same again, as if the answer had been lost.
        again = await client.send(ChannelAction("accept", accepted, "channel", attempt=2))
        assert again == ActionResult(True, True, "ready_for_pick_up")
        late = await client.send(ChannelAction("accept", rejected, "channel"))
        assert (late.confirmed, late.raw_status) == (False, "cancel_by_application_user")


async def test_pedidosya(db_session, fake_stack, local, simulator, tenant) -> None:
    from datetime import UTC, datetime, timedelta

    connection = await _connect(db_session, fake_stack, local, Channel.PEDIDOSYA)
    own = await _order(simulator, connection, delivery_by="merchant")
    theirs = await _order(simulator, connection)
    cancelled = await _order(simulator, connection)
    clients = ChannelClients(
        settings=local, secret_store=fake_stack.secret_store, limits=NoLimits()
    )
    now = datetime.now(UTC)
    async with clients.open(db_session, tenant.id, Channel.PEDIDOSYA) as client:
        found = await client.list_orders(now - timedelta(hours=1), now + timedelta(minutes=1))
        assert [order["status"] for order in found] == ["RECEIVED"] * 3
        for kind, order, delivery_by, status in (
            ("accept", own, "merchant", "ACCEPTED"),
            ("dispatched", own, "merchant", "DISPATCHED"),
            ("ready", theirs, "channel", "READY_FOR_PICKUP"),
            ("cancel", cancelled, "channel", "CANCELLED"),
        ):
            action = ChannelAction(
                kind,
                order["order_id"],
                delivery_by,
                minutes=10,
                reason="TOO_BUSY",
                items=tuple(order["body"]["items"]),
            )
            assert await client.send(action) == ActionResult(True)
            assert await client.get_status(order["order_id"]) == status


async def test_connecting_again_replaces_the_secrets(
    db_session, fake_stack, local, tenant
) -> None:
    first = await _connect(db_session, fake_stack, local, Channel.RAPPI)
    before = (first.store_id, first.credentials_ref, first.webhook_secrets_ref)
    second = await _connect(db_session, fake_stack, local, Channel.RAPPI)
    assert second.id == first.id
    assert second.store_id != before[0]
    for reference in (second.credentials_ref, second.webhook_secrets_ref):
        assert await fake_stack.secret_store.read(reference)


async def test_the_worker_changes_the_format(db_session, fake_stack, local, tenant) -> None:
    calls = {}
    original = fake_stack.n8n.ensure_workflow

    async def spy(channel, ctx, **options):
        calls[channel] = (options["profile"].profile_version, options["parameters"])
        return await original(channel, ctx, **options)

    fake_stack.n8n.ensure_workflow = spy
    connections = {
        channel: await _connect(db_session, fake_stack, local, channel)
        for channel in (Channel.RAPPI, Channel.PEDIDOSYA)
    }
    routes = fake_stack.state.traefik_routes
    assert routes["webhook-pizzeria-rappi"]["events"] == list(WEBHOOK_EVENTS.values())
    assert routes["webhook-pizzeria-pedidosya"]["public_path"] == "/webhooks/pizzeria/pedidosya"
    for channel, minutes in ((Channel.RAPPI, 4), (Channel.PEDIDOSYA, 0)):
        version, parameters = calls[channel]
        assert version == f"{channel.value}-v1"
        assert json.loads(parameters["connection"]) == {
            "store_id": connections[channel].store_id,
            "chain_id": connections[channel].chain_id,
            "currency": "ARS",
            "answer_minutes": minutes,
        }
    # PedidosYa signs for Convoy. In Rappi the secret is only of the platform.
    read = fake_stack.secret_store.read
    keys = {}
    for channel, connection in connections.items():
        config = await get_source_config(db_session, tenant.id, channel)
        await db_session.refresh(config)
        keys[channel] = (
            await read(config.hmac_secret_ref),
            json.loads(await read(connection.webhook_secrets_ref)),
        )
    assert keys[Channel.PEDIDOSYA][0] == keys[Channel.PEDIDOSYA][1]["order"]
    assert keys[Channel.RAPPI][0] not in keys[Channel.RAPPI][1].values()
