"""Contract: specs/008-channel-integrations/contracts/channel-events.md, Rappi."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient

from admin_api.api.deps import get_session
from admin_api.api.gateway import webhooks
from admin_api.api.gateway.webhooks import get_secret_store
from admin_api.core.metrics import REGISTRY
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.connections import (
    ChannelConnection,
    ConnectionEnvironment,
    ConnectionStatus,
)
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.gateway_main import create_app
from admin_api.services.ingestion.channel_profiles import RAPPI_FORMAT, TEST_FORMAT

STORE = "30000011"
SECRETS = {
    event: f"secret of {event}"
    for event in ("NEW_ORDER", "ORDER_EVENT_CANCEL", "ORDER_OTHER_EVENT", "PING")
}
KINDS = {
    "new-order": "NEW_ORDER",
    "order-event-cancel": "ORDER_EVENT_CANCEL",
    "order-other-event": "ORDER_OTHER_EVENT",
    "ping": "PING",
}
NEW_ORDER = (
    '{"order_detail": {"order_id": "392625", "totals": {"total_order": 184.10}},\n'
    ' "customer": {"first_name": "Persona-Secreta"}, "store": {"internal_id": "30000011"}}'
)
EVENT = json.dumps({"event": "close_order", "order_id": "392625", "store_id": STORE})
PING = json.dumps({"store_id": STORE})


@pytest.fixture
async def config(db_session, fake_stack) -> ChannelSourceConfig:
    tenant = Tenant(
        slug="pizzeria", name="P", country_code="AR", plan_code="pro", status=TenantStatus.ACTIVE
    )
    db_session.add(tenant)
    await db_session.flush()
    store = fake_stack.secret_store
    row = ChannelSourceConfig(
        tenant_id=tenant.id, channel=Channel.RAPPI, convoy_project_id="p", source_id="s",
        source_url="http://localhost:5005/ingest/abc", public_url="x", route_name="r",
        endpoint_id="e", subscription_id="s", n8n_workflow_id="w",
        verifier_profile_version=RAPPI_FORMAT, status=SourceConfigStatus.CONFIGURED,
        configured_at=utcnow(),
        hmac_secret_ref=(await store.put("source", "source secret")).store_reference,
    )
    connection = ChannelConnection(
        tenant_id=tenant.id, channel=Channel.RAPPI, country="AR", store_id=STORE,
        environment=ConnectionEnvironment.SANDBOX, status=ConnectionStatus.CONNECTED,
        credentials_ref="c",
        webhook_secrets_ref=(await store.put("hooks", json.dumps(SECRETS))).store_reference,
    )
    db_session.add_all([row, connection])
    await db_session.commit()
    return row


@pytest.fixture
async def gateway(settings, session_factory, fake_stack, config):
    app = create_app(settings)

    async def session():
        async with session_factory() as opened:
            yield opened

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_secret_store] = lambda: fake_stack.secret_store
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://gateway") as client:
        yield client


@pytest.fixture
def convoy(settings):
    with respx.mock(base_url=settings.convoy_internal_url, assert_all_called=False) as mock:
        mock.post("/ingest/abc", name="ingest").respond(200)
        mock.get("/health", name="health").respond(200)
        yield mock


async def send(gateway, path: str, body: str | bytes, *, slug="pizzeria", age=0, **changes):
    content = body.encode() if isinstance(body, str) else body
    moment = str(changes.get("moment", int(time.time()) - age))
    secret = changes.get("secret", SECRETS.get(KINDS.get(path, ""), ""))
    signed = changes.get("signed", content)
    sign = hmac.new(secret.encode(), moment.encode() + b"." + signed, hashlib.sha256).hexdigest()
    header = changes.get("header", f"t={moment},sign={sign}".encode())
    return await gateway.post(
        f"/webhooks/{slug}/rappi/{path}", content=content, headers={"Rappi-Signature": header}
    )


async def test_an_order_enters_convoy_signed_again(gateway, convoy) -> None:
    response = await send(gateway, "new-order", NEW_ORDER)
    assert (response.status_code, response.json()) == (200, {"status": "OK"})
    request = convoy["ingest"].calls.last.request
    expected = hmac.new(b"source secret", request.content, hashlib.sha256).hexdigest()
    assert request.headers["X-Channel-Gateway-Signature"] == expected
    sent = json.loads(request.content)
    assert (sent["event_id"], sent["event"]) == ("rappi:392625:new_order", "new_order")
    assert sent["sent_at"].endswith("Z") and sent["payload"] == json.loads(NEW_ORDER)
    # As it arrived, with its numbers.
    assert NEW_ORDER.encode() in request.content


async def test_the_other_events_carry_their_name(gateway, convoy) -> None:
    for path, event in (("order-other-event", "close_order"), ("order-event-cancel", "cancel_by_user")):
        body = json.dumps({"event": event, "order_id": 392625, "store_id": int(STORE)})
        assert (await send(gateway, path, body)).status_code == 200
        sent = json.loads(convoy["ingest"].calls.last.request.content)
        assert (sent["event_id"], sent["event"]) == (f"rappi:392625:{event}", event)


async def test_unknown_addresses(gateway, convoy, db_session, config) -> None:
    for slug, path in (("nadie", "ping"), ("pizzeria", "other"), ("pizzeria", "NEW_ORDER")):
        assert (await send(gateway, path, PING, slug=slug)).status_code == 404
    assert (await gateway.post("/webhooks/pizzeria/pedidosya/new-order")).status_code == 404
    # The size does not matter yet.
    big = b"x" * (webhooks.MAX_BODY_BYTES + 1)
    assert (await send(gateway, "other", big)).status_code == 404
    config.verifier_profile_version = TEST_FORMAT
    await db_session.commit()
    assert (await send(gateway, "ping", PING)).status_code == 404


async def test_size_before_signature(gateway, convoy) -> None:
    big = b"x" * (webhooks.MAX_BODY_BYTES + 1)
    assert (await send(gateway, "new-order", big, header="")).status_code == 413


@pytest.mark.parametrize(
    "changes",
    [
        {"header": ""},
        {"header": "t=,sign="},
        {"header": "basura"},
        {"header": "t=1,sign=ñ".encode()},
        {"secret": SECRETS["PING"]},
        {"secret": ""},
        {"signed": NEW_ORDER.replace("184.10", "184.1").encode()},
        {"age": 301},
        # Not 301: the seconds that pass until it arrives bring it closer.
        {"age": -310},
        {"moment": "٣"},
        {"moment": "-5"},
    ],
)
async def test_signatures_that_are_not_valid(gateway, convoy, changes) -> None:
    assert (await send(gateway, "new-order", NEW_ORDER, **changes)).status_code == 401
    assert not convoy["ingest"].called


async def test_four_minutes_are_not_too_old(gateway, convoy) -> None:
    assert (await send(gateway, "new-order", NEW_ORDER, age=240)).status_code == 200


async def test_another_store(gateway, convoy) -> None:
    other = NEW_ORDER.replace(STORE, "1")
    assert (await send(gateway, "new-order", other)).status_code == 403
    assert (await send(gateway, "new-order", other, age=301)).status_code == 401
    assert (await send(gateway, "ping", '{"store_id": "1"}')).status_code == 403
    assert (await send(gateway, "ping", "{}")).status_code == 403
    assert not convoy["ingest"].called


@pytest.mark.parametrize(
    "body",
    ["", "[]", "{", '{"store_id": "30000011"}',
     '{"event": "close_order", "store_id": "30000011"}',
     '{"event": "a:b", "order_id": "1", "store_id": "30000011"}',
     '{"event": "arrive", "order_id": "1/2", "store_id": "30000011"}'],
)
async def test_bodies_without_form(gateway, convoy, body) -> None:
    assert (await send(gateway, "order-other-event", body)).status_code == 422
    assert not convoy["ingest"].called


async def _answers(gateway) -> tuple:
    ping = await send(gateway, "ping", PING)
    order = await send(gateway, "new-order", NEW_ORDER)
    return ping.status_code, ping.json()["status"], order.status_code


async def test_ping_says_if_an_order_would_enter(gateway, convoy, db_session, config) -> None:
    assert await _answers(gateway) == (200, "OK", 200)
    closed = (200, "UNAVAILABLE", 503)
    for status in (SourceConfigStatus.DISABLED, SourceConfigStatus.PENDING_CREDENTIALS):
        config.status = status
        await db_session.commit()
        assert await _answers(gateway) == closed
    config.status = SourceConfigStatus.CONFIGURED
    tenant = await db_session.get(Tenant, config.tenant_id)
    tenant.status = TenantStatus.SUSPENDED
    await db_session.commit()
    assert await _answers(gateway) == closed
    assert convoy["ingest"].call_count == 1


@pytest.mark.parametrize("failure", [httpx.ConnectError("down"), httpx.Response(500)])
async def test_convoy_down(gateway, convoy, failure) -> None:
    result = (
        {"side_effect": failure} if isinstance(failure, Exception) else {"return_value": failure}
    )
    convoy["health"].mock(**result)
    convoy["ingest"].mock(**result)
    assert await _answers(gateway) == (200, "UNAVAILABLE", 503)


async def test_secrets_that_cannot_be_read(gateway, convoy, fake_stack) -> None:
    fake_stack.state.secrets.clear()
    assert (await send(gateway, "ping", PING)).status_code == 503


async def test_no_log_has_the_body(gateway, convoy, capsys) -> None:
    for changes in ({}, {"age": 301}):
        await send(gateway, "new-order", NEW_ORDER, **changes)
    await send(gateway, "new-order", NEW_ORDER.replace(STORE, "1"))
    convoy["ingest"].respond(500)
    await send(gateway, "new-order", NEW_ORDER)
    output = "".join(capsys.readouterr())
    assert "rappi:392625:new_order" in output
    for private in ("Persona-Secreta", "184.1", *SECRETS.values(), "source secret"):
        assert private not in output


async def test_the_notices_are_counted(gateway, convoy, config, db_session) -> None:
    def counted(event: str) -> list[float]:
        labels = {"channel": "rappi", "event": event}
        return [
            REGISTRY.get_sample_value(
                "admin_api_channel_notices_total", {**labels, "outcome": outcome}
            ) or 0
            for outcome in ("accepted", "rejected", "unavailable")
        ]

    before = counted("new_order"), counted("ping")
    await _answers(gateway)
    await send(gateway, "new-order", NEW_ORDER, age=301)
    config.status = SourceConfigStatus.DISABLED
    await db_session.commit()
    await _answers(gateway)
    after = counted("new_order"), counted("ping")
    grown = [[b - a for a, b in zip(*pair, strict=True)] for pair in zip(before, after, strict=True)]
    assert grown == [[1, 1, 1], [1, 0, 1]]
