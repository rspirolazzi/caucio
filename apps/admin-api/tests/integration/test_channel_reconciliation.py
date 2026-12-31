"""What the platform does to find the orders whose notice was lost."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from admin_api.core.metrics import REGISTRY
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.connections import ConnectionStatus
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.tenant import TenantStatus
from admin_api.services.connections.credentials import ChannelClients, get_connection
from admin_api.services.connections.reconciliation import only_one, reconcile_channel
from admin_api.services.ingestion.order_states import medusa_context
from admin_api.services.ingestion.source_config import get_source_config
from admin_api.workers.celery_app import celery_app
from tests.channel_fakes import FakeChannels, connection_body
from tests.helpers import ADMIN_HEADERS, active_tenant, run_channel_change
from tests.integration.test_channel_orders import event, full
from tests.integration.test_channel_orders import tenant as merchant  # noqa: F401
from tests.integration.test_channel_simulator import NoLimits, simulator  # noqa: F401
from tests.node_helpers import run_node_json

SECONDS = timedelta(seconds=1)
RAPPI, PEYA = Channel.RAPPI, Channel.PEDIDOSYA


def ago(seconds: float) -> str:
    return (datetime.now(UTC) - seconds * SECONDS).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def rappi_order(order_id: str, seconds: float = 5) -> dict:
    detail = {"order_id": order_id, "created_at": ago(seconds), "totals": {"total_order": 184.1}}
    return {"order_detail": detail, "store": {"internal_id": "rappi-1", "name": "Ñandú"}}


def peya_order(order_id: str, status: str = "RECEIVED", seconds: float = 5) -> dict:
    client = {"store_id": "pedidosya-1", "chain_id": "chain-1"}
    dates = {"created_at": ago(seconds), "updated_at": ago(seconds)}
    return {"order_id": order_id, "status": status, "client": client, "sys": dates, "items": []}


def here(order_id: str, raw_status: str, seconds: float = 5, quiet: int = 0) -> dict:
    return {
        "order_id": order_id, "raw_status": raw_status, "updated_at": ago(seconds),
        "quiet_seconds": quiet,
    }


@pytest.fixture
def channels(monkeypatch) -> FakeChannels:
    return FakeChannels().install(monkeypatch)


class Platform:
    def __init__(self, client, db, factory, stack, settings, channels) -> None:
        self.client, self.db, self.factory = client, db, factory
        self.stack, self.settings, self.channels = stack, settings, channels
        self.limits = NoLimits()
        self.convoy: respx.Route | None = None

    async def tenant(self, name: str = "Pizzeria", *channels: Channel, store: str = ""):
        channels = channels or (RAPPI, PEYA)
        tenant = await active_tenant(
            self.db, self.client, self.stack, self.settings, name=name,
            channels=[channel.value for channel in channels],
        )
        for channel in channels:
            changes = {"store_id": f"{channel.value}-{store}"} if store else {}
            response = await self.client.put(
                f"/admin/tenants/{tenant.id}/channels/{channel.value}/connection",
                headers=ADMIN_HEADERS, json=connection_body(channel.value, **changes),
            )
            assert response.status_code == 202, response.text
            engine = self.db.bind
            assert await run_channel_change(
                engine, response.json()["id"], self.stack, self.settings
            ) == "succeeded"
        return tenant

    async def knows(self, tenant, channel: Channel, *orders: dict) -> None:
        instance, _ = await medusa_context(self.db, tenant.id, self.stack)
        self.stack.state.channel_orders[instance.external_id, channel.value] = list(orders)

    async def run(self, channel: Channel) -> dict[str, int]:
        clients = ChannelClients(
            settings=self.settings, secret_store=self.stack.secret_store, limits=self.limits,
            medusa=self.stack.medusa,
        )
        return await reconcile_channel(
            self.factory, channel, stack=self.stack, settings=self.settings,
            clients=clients, limits=self.limits,
        )

    async def connection(self, tenant, channel: Channel):
        connection = await get_connection(self.db, tenant.id, channel)
        await self.db.refresh(connection)
        return connection

    def sent(self) -> list[dict]:
        return [json.loads(call.request.content) for call in self.convoy.calls]


@pytest.fixture
async def platform(client, db_session, session_factory, fake_stack, settings, channels):
    platform = Platform(client, db_session, session_factory, fake_stack, settings, channels)
    with respx.mock(assert_all_called=False) as router:
        platform.convoy = router.post(url__startswith=settings.convoy_internal_url)
        platform.convoy.respond(200)
        yield platform


async def test_a_missing_order_of_rappi_enters_as_its_notice(platform) -> None:
    tenant = await platform.tenant()
    order = rappi_order("1")
    platform.channels.orders["rappi-1"] = [order, rappi_order("2")]
    await platform.knows(tenant, RAPPI, here("2", "new_order"))
    assert await platform.run(RAPPI) == {"connections": 1, "notices": 1}

    [notice] = platform.sent()
    assert notice["event_id"] == "rappi:1:new_order" and notice["event"] == "new_order"
    assert notice["payload"] == order
    # The time to answer counts from here.
    assert notice["sent_at"][:19] == order["order_detail"]["created_at"][:19]
    config = await get_source_config(platform.db, tenant.id, RAPPI)
    request = platform.convoy.calls[0].request
    assert config.source_url.endswith(request.url.path)
    secret = await platform.stack.secret_store.read(config.hmac_secret_ref)
    expected = hmac.new(secret.encode(), request.content, hashlib.sha256).hexdigest()
    assert request.headers["X-Channel-Gateway-Signature"] == expected
    assert (await platform.connection(tenant, RAPPI)).reconciled_until is not None


async def test_a_missing_order_of_pedidosya_enters_as_its_notice(platform) -> None:
    tenant = await platform.tenant()
    order = peya_order("1")
    platform.channels.orders["pedidosya-1"] = [order, peya_order("2")]
    # The clocks and the digits of each service are different.
    known = here("2", "RECEIVED")
    known["updated_at"] = platform.channels.orders["pedidosya-1"][1]["sys"]["updated_at"]
    await platform.knows(tenant, PEYA, known)
    assert await platform.run(PEYA) == {"connections": 1, "notices": 1}
    assert platform.sent() == [order]
    request = platform.convoy.calls[0].request
    expected = hmac.new(b"the-secret-of-the-notices", request.content, hashlib.sha256).hexdigest()
    assert request.headers["X-DH-Signature"] == expected


async def test_what_never_got_here_is_sent_again_with_another_identifier(platform) -> None:
    """Convoy discards what it already received, also if the workflow failed until the end."""
    tenant = await platform.tenant()
    late = peya_order("2", seconds=700)
    platform.channels.orders["rappi-1"] = [rappi_order("1", seconds=250)]
    platform.channels.orders["pedidosya-1"] = [late, peya_order("3", seconds=4000)]
    await platform.run(RAPPI)
    await platform.run(PEYA)
    rappi, *others = platform.sent()
    assert rappi["event_id"] == "rappi:1:new_order:2"
    sent = [order["sys"]["updated_at"] for order in others]
    assert sent[0] == late["sys"]["updated_at"].replace("Z", "000005Z")
    assert sent[1].endswith("000016Z")
    # It is still the same moment for the workflow and for Medusa.
    assert run_node_json(
        f"console.log(JSON.stringify(Date.parse({json.dumps(sent[0])})"
        f" === Date.parse({json.dumps(late['sys']['updated_at'])})))"
    ) is True
    # Until it is here, it is asked again.
    until = (await platform.connection(tenant, PEYA)).reconciled_until
    assert (utcnow() - until.replace(tzinfo=UTC)).total_seconds() > 3900


async def test_the_changes_that_were_lost(platform) -> None:
    tenant = await platform.tenant()
    platform.channels.history |= {
        "1": [
            {"event": "taken_visible_order", "event_time": ago(900)},
            {"event": "ready_for_pick_up", "event_time": ago(60)},
            {"event": "hand_to_domiciliary", "event_time": ago(30)},
        ],
        # The last one that is here says nothing about the state.
        "2": [
            {"event": "hand_to_domiciliary", "event_time": ago(900)},
            {"event": "close_order", "event_time": ago(50)},
        ],
        "3": [{"event": "taken_visible_order", "event_time": ago(900)}],
        "p1": [peya_order("p1", "CANCELLED", 40)],
        "p2": [peya_order("p2", "RECEIVED", 900)],
    }
    await platform.knows(
        tenant, RAPPI,
        here("1", "taken_visible_order", 900, 900), here("2", "arrive", 800, 800),
        here("3", "taken_visible_order", 900, 900), here("gone", "new_order", 900, 900),
        here("4", "taken_visible_order"),
    )
    await platform.knows(
        tenant, PEYA, here("p1", "RECEIVED", 900, 900), here("p2", "RECEIVED", 899, 900)
    )
    assert (await platform.run(RAPPI))["notices"] == 3
    assert [notice["event_id"] for notice in platform.sent()] == [
        "rappi:1:ready_for_pick_up", "rappi:1:hand_to_domiciliary", "rappi:2:close_order",
    ]
    last = platform.sent()[-1]
    assert last["payload"] == {"event": "close_order", "order_id": "2", "store_id": "rappi-1"}
    assert ("history 4", "rappi-1") not in platform.channels.calls
    assert (await platform.run(PEYA))["notices"] == 1
    assert platform.sent()[-1]["status"] == "CANCELLED"


async def test_an_order_without_news_is_not_asked_all_the_time(platform, redis_client) -> None:
    from admin_api.integrations.channels.limits import ChannelLimits

    tenant = await platform.tenant()
    platform.limits = ChannelLimits(redis_client)
    platform.channels.history["1"] = []
    await platform.knows(tenant, RAPPI, here("1", "new_order", 900, 900))
    await platform.run(RAPPI)
    await platform.run(RAPPI)
    assert platform.channels.calls.count(("history 1", "rappi-1")) == 1


async def test_it_only_advances_if_convoy_received_everything(platform) -> None:
    tenant = await platform.tenant()
    platform.channels.orders["pedidosya-1"] = [peya_order("1"), peya_order("2")]
    platform.convoy.side_effect = [httpx.Response(200), httpx.Response(503)]
    assert (await platform.run(PEYA))["failed"] == 1
    assert (await platform.connection(tenant, PEYA)).reconciled_until is None
    platform.convoy.side_effect = httpx.ConnectError("down")
    assert (await platform.run(PEYA))["failed"] == 1

    platform.convoy.side_effect = None
    assert (await platform.run(PEYA))["notices"] == 2
    connection = await platform.connection(tenant, PEYA)
    until = connection.reconciled_until.replace(tzinfo=UTC)
    await platform.run(PEYA)
    # With some overlap, and never before what the channel can be asked.
    assert until - platform.channels.since[-1] == timedelta(minutes=10)
    connection.reconciled_until = utcnow() - timedelta(days=9)
    await platform.db.commit()
    await platform.run(PEYA)
    assert utcnow() - platform.channels.since[-1] < timedelta(hours=24, minutes=1)


async def test_without_medusa_convoy_keeps_them(platform) -> None:
    tenant = await platform.tenant()
    platform.stack.medusa.failure_step = "medusa_compare_orders"
    platform.channels.orders["rappi-1"] = [rappi_order("1", seconds=200)]
    assert (await platform.run(RAPPI))["notices"] == 1
    assert platform.sent()[0]["event_id"] == "rappi:1:new_order"
    assert (await platform.connection(tenant, RAPPI)).reconciled_until is None


async def test_one_that_fails_does_not_stop_the_others(platform, monkeypatch, caplog) -> None:
    # The sessions of SQLite share one connection here, so a rollback would reach the others.
    monkeypatch.setattr("admin_api.services.connections.reconciliation.AT_ONCE", 1)
    broken = await platform.tenant("Rota", RAPPI, store="broken")
    limited = await platform.tenant("Limitada", RAPPI, store="limited")
    fine = await platform.tenant("Sana", RAPPI, store="fine")
    for store in ("limited", "fine"):
        platform.channels.orders[f"rappi-{store}"] = [rappi_order(store)]
    # Not even with something that no channel should answer.
    platform.channels.orders["rappi-broken"] = [{"order_detail": {"order_id": {"Juana": 1}}}, 7]
    platform.channels.limited.add("rappi-limited")
    platform.channels.history["old"] = [{"event": "close_order", "event_time": ago(20)}]
    await platform.knows(limited, RAPPI, here("old", "new_order", 900, 900))
    totals = await platform.run(RAPPI)
    assert totals["connections"] == 3 and totals["failed"] == 1 and totals["limited"] == 1
    # The limit is only of the list.
    assert {notice["event_id"] for notice in platform.sent()} == {
        "rappi:fine:new_order", "rappi:old:close_order"
    }
    assert (await platform.connection(fine, RAPPI)).reconciled_until is not None
    for tenant in (broken, limited):
        assert (await platform.connection(tenant, RAPPI)).reconciled_until is None
    assert "Juana" not in caplog.text


async def test_who_cannot_receive_is_not_asked(platform) -> None:
    suspended = await platform.tenant("Suspendida", RAPPI, store="1s")
    disabled = await platform.tenant("Apagada", RAPPI, store="1d")
    rejected = await platform.tenant("Rechazada", RAPPI, store="1r")
    half = await platform.tenant("A medias", RAPPI, store="1h")
    suspended.status = TenantStatus.SUSPENDED
    config = await get_source_config(platform.db, disabled.id, RAPPI)
    config.status = SourceConfigStatus.DISABLED
    connection = await platform.connection(rejected, RAPPI)
    connection.status, connection.checked_at = ConnectionStatus.CREDENTIALS_REJECTED, utcnow()
    (await platform.connection(half, RAPPI)).status = ConnectionStatus.CONNECTING
    await platform.db.commit()
    platform.channels.calls.clear()
    assert await platform.run(RAPPI) == {"connections": 0}
    assert platform.channels.calls == []

    # The channel could have been the one that failed.
    connection.checked_at = utcnow() - timedelta(minutes=11)
    await platform.db.commit()
    assert (await platform.run(RAPPI))["connections"] == 1
    assert (await platform.connection(rejected, RAPPI)).status == ConnectionStatus.CONNECTED


async def test_a_run_ends_before_the_next_one(platform, monkeypatch) -> None:
    from admin_api.services.connections import reconciliation
    from tests import channel_fakes

    await platform.tenant()

    async def hang(*_args):
        await asyncio.sleep(30)

    monkeypatch.setattr(channel_fakes.FakeClient, "list_orders", hang)
    monkeypatch.setattr(reconciliation, "RUN_SECONDS", 0.2)
    assert (await platform.run(RAPPI))["unfinished"] == 1


@pytest.mark.integration
async def test_only_one_at_a_time(postgres_container) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    server = f"{postgres_container.get_container_host_ip()}:{postgres_container.get_exposed_port(5432)}"
    account = f"{postgres_container.username}:{postgres_container.password}"
    engine = create_async_engine(
        f"postgresql+asyncpg://{account}@{server}/{postgres_container.dbname}"
    )
    try:
        async with only_one(engine, RAPPI) as first, only_one(engine, RAPPI) as second:
            async with only_one(engine, PEYA) as other:
                assert (first, second, other) == (True, False, True)
        async with only_one(engine, RAPPI) as again:
            assert again
    finally:
        await engine.dispose()


def test_it_is_scheduled() -> None:
    schedule = celery_app.conf.beat_schedule
    for channel, seconds in (("rappi", 60), ("pedidosya", 120)):
        entry = schedule[f"reconcile-orders-of-{channel}"]
        assert entry["task"] in celery_app.tasks
        assert celery_app.conf.task_routes[entry["task"]] == {"queue": "channels"}
        assert (entry["args"], entry["schedule"]) == ((channel,), seconds)
        assert entry["options"]["expires"] < seconds


@pytest.mark.integration
async def test_what_medusa_answers(merchant) -> None:  # noqa: F811
    compare = """
const { compareOrders } = await load("services/channel-actions/store.ts");
emit(await compareOrders(pool, "rappi", ["R-1", "other"]));"""
    merchant.send(full())
    answer = merchant.run(compare)
    assert answer["quiet"] == [] and [row["order_id"] for row in answer["known"]] == ["R-1"]
    assert answer["known"][0]["raw_status"] == "new_order"
    assert answer["known"][0]["updated_at"] == "2026-05-10T12:00:00.000Z"

    async def quiet(**values) -> list[str]:
        for name, value in values.items():
            await merchant.db.execute(f"UPDATE \"order\" SET {name} = {value} WHERE id = 'o1'")
        return [row["order_id"] for row in merchant.run(compare)["quiet"]]

    assert await quiet(updated_at="now() - interval '11 minutes'") == ["R-1"]
    assert await quiet(channel_contract="NULL") == []
    assert await quiet(channel_contract="'rappi-v1'", canonical_status="'DELIVERED'") == []
    assert await quiet(canonical_status="'READY'", updated_at="now() - interval '8 days'") == []


@pytest.mark.integration
async def test_what_arrives_late_is_not_a_new_order(merchant) -> None:  # noqa: F811
    """It can be seen, but nobody has to run to prepare it."""
    soon = (datetime.now(UTC) + timedelta(minutes=4)).isoformat()
    [closed] = merchant.send(full(status="CANCELLED", raw_status="CANCELLED", respond_by=soon))
    assert closed["status"] == "CANCELLED"
    assert "order.created" not in await merchant.kinds()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("minutes", "status", "told"),
    # Somebody accepted the last one in another application, so it has to be prepared.
    [(4, "CREATED", True), (-1, "CREATED", False), (-1, "IN_PREPARATION", True)],
)
async def test_an_order_that_expired_during_the_outage(
    merchant, minutes, status, told  # noqa: F811
) -> None:
    limit = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()
    merchant.send(full(status=status, respond_by=limit))
    assert ("order.created" in await merchant.kinds()) is told


@pytest.mark.integration
async def test_an_old_change_does_not_go_back(merchant) -> None:  # noqa: F811
    merchant.send(full(), event("ready", "READY", 9))
    [late] = merchant.send(event("taken", "IN_PREPARATION", 5))
    assert late["status"] == "READY"


@pytest.mark.integration
async def test_many_pages_of_the_simulator(
    client, db_session, session_factory, fake_stack, settings, simulator, monkeypatch  # noqa: F811
) -> None:
    from tests.integration.test_channel_simulator import _connect, _order

    settings = settings.model_copy(update={"channel_sandbox_pedidosya_url": simulator})
    await active_tenant(
        db_session, client, fake_stack, settings, name="Pizzeria", channels=["pedidosya"]
    )
    connection = await _connect(db_session, fake_stack, settings, PEYA)
    orders = await asyncio.gather(*(_order(simulator, connection) for _ in range(5)))
    # The channel is asked by whole seconds.
    await asyncio.sleep(1)
    delivered: list[dict] = []

    async def deliver(_settings, _profile, _url, _secret, content: bytes) -> bool:
        delivered.append(json.loads(content))
        return True

    monkeypatch.setattr("admin_api.services.connections.reconciliation.deliver", deliver)
    monkeypatch.setattr("admin_api.integrations.channels.pedidosya.PAGE_SIZE", 2)
    platform = Platform(client, db_session, session_factory, fake_stack, settings, None)
    assert (await platform.run(PEYA))["notices"] == 5
    assert {order["order_id"] for order in delivered} == {
        order["order_id"] for order in orders
    }


async def test_the_recovery_is_counted(platform) -> None:
    def counted() -> list[float]:
        labels = {"channel": "rappi"}
        return [
            REGISTRY.get_sample_value("admin_api_channel_recovered_notices_total", labels) or 0,
            *(
                REGISTRY.get_sample_value(
                    "admin_api_channel_recoveries_total", {**labels, "outcome": outcome}
                ) or 0
                for outcome in ("completed", "limited", "failed")
            ),
        ]

    before = counted()
    await platform.tenant()
    platform.channels.orders["rappi-1"] = [rappi_order("1"), rappi_order("2")]
    await platform.run(RAPPI)
    platform.channels.limited.add("rappi-1")
    await platform.run(RAPPI)
    platform.channels.down = True
    await platform.run(RAPPI)
    assert [b - a for a, b in zip(before, counted(), strict=True)] == [2, 1, 1, 1]
