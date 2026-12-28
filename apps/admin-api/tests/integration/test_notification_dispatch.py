"""The dispatcher against PostgreSQL and a recording gateway."""

from __future__ import annotations

import json

import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.dispatch_helpers import GATEWAY_DOWN, Gateway, Tenant
from tests.node_helpers import ROOT
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

CONTRACT = yaml.safe_load(
    (ROOT / "specs/004-order-notifications/contracts/gateway.openapi.yaml").read_text("utf-8")
)
EMAIL = "ana.perez@example.com"


@pytest.fixture
def gateway():
    server = Gateway()
    yield server
    server.server.shutdown()
    server.server.server_close()


@pytest.fixture
async def tenant(postgres_container, gateway):
    async with tenant_database(postgres_container) as (connection, url):
        tenant = Tenant(connection, url, gateway)
        await tenant.enable("email")
        yield tenant


async def test_a_transition_sends_one_email_with_the_link(tenant, gateway) -> None:
    await tenant.order("o1", email=EMAIL)
    # The event is dispatched by the transition itself, and repeating it sends nothing.
    tenant.run('await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); await dispatch(); emit(1);')
    [sent] = gateway.deliveries
    Draft202012Validator(
        {"$ref": "#/components/schemas/DeliveryRequest", "components": CONTRACT["components"]}
    ).validate(sent)
    [row] = await tenant.rows()
    assert (sent["delivery_id"], sent["attempt"], sent["channel"]) == (str(row["id"]), 1, "email")
    assert sent["recipient"] == {"kind": "consumer", "id": row["recipient_id"], "email": EMAIL}
    assert "R-o1" in sent["content"]["body"] and "Pizzería Uno" in sent["content"]["body"]
    assert sent["content"]["action_url"].startswith("http://track.localhost/demo#")
    assert (row["status"], row["attempts"], row["lease_until"]) == ("sent", 1, None)
    assert EMAIL not in row["destination_masked"]


async def test_concurrent_dispatchers_do_not_duplicate(tenant, gateway) -> None:
    for number in range(8):
        await tenant.order(f"o{number}", email=f"ana{number}@example.com")
    gateway.delay = 0.02
    tenant.run(
        """
delete process.env.NOTIFICATIONS_GATEWAY_URL;
for (let i = 0; i < 8; i++) await move(`o${i}`, "IN_TRANSIT");
process.env.NOTIFICATIONS_GATEWAY_URL = """ + json.dumps(gateway.url) + """;
await Promise.all([dispatch(), dispatch(), dispatch()]);
emit(1);"""
    )
    assert len(gateway.deliveries) == 8
    assert len({item["delivery_id"] for item in gateway.deliveries}) == 8
    assert [row["status"] for row in await tenant.rows()] == ["sent"] * 8


async def test_without_a_channel_it_is_recorded_and_the_order_advances(tenant, gateway) -> None:
    await tenant.order("bare")
    await tenant.order("masked", email="a***@example.com")
    tenant.run('for (const id of ["old", "bare", "masked"]) await move(id, "IN_TRANSIT"); '
               "await wakeDispatcher(pool); emit(1);")
    rows = await tenant.rows()
    assert {(r["channel"], r["status"], r["reason"]) for r in rows} == {
        ("none", "unavailable", "NO_CHANNEL_AVAILABLE")
    }
    assert len(rows) == 3 and gateway.deliveries == []
    assert await tenant.connection.fetchval(
        """SELECT count(*) FROM "order" WHERE canonical_status = 'IN_TRANSIT'"""
    ) == 3


async def test_online_consumer_gets_the_inbox_and_no_email(tenant, gateway) -> None:
    await tenant.connection.execute(
        "INSERT INTO notification_channel (channel, is_configured, is_enabled)"
        " VALUES ('in_app', true, true) ON CONFLICT (channel)"
        " DO UPDATE SET is_configured = true, is_enabled = true"
    )
    gateway.online = True
    await tenant.order("o1", email=EMAIL)
    tenant.run('await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); emit(1);')
    [sent] = gateway.deliveries
    assert sent["channel"] == "in_app"
    assert sent["recipient"] == {"kind": "order", "id": "o1"}


async def test_ingestion_creates_the_consumer_and_does_not_announce_the_creation(
    tenant, gateway
) -> None:
    payload = {
        "channel": "rappi", "external_order_id": "X-1", "event_id": "evt-1", "status": "CREATED",
        "raw_status": "created", "mapping_missing": False,
        "customer": {"external_id": "c-9", "email": EMAIL}, "items": [],
    }
    tenant.run(f"""
const payload = {json.dumps(payload)};
const orders = {{ createOrders: async () => {{
  await pool.query(`INSERT INTO "order" (id) VALUES ('new')`);
  return {{ id: "new" }};
}}, updateOrders: async () => {{}} }};
await upsertIngestedOrder(orders, pool, payload);
await upsertIngestedOrder(orders, pool, payload);
await wakeDispatcher(pool);
emit(1);""")
    [row] = await tenant.rows()
    assert (row["type"], row["status"], row["reason"]) == (
        "order.created", "disabled", "EVENT_DISABLED",
    )
    [consumer] = await tenant.connection.fetch("SELECT * FROM notification_consumer")
    assert consumer["email"] == EMAIL and "c-9" not in consumer["identity_key"]
    assert gateway.deliveries == []


async def test_suspended_and_rejected_deliveries_are_closed(tenant, gateway) -> None:
    await tenant.order("o1", email=EMAIL)
    await tenant.order("o2", email=EMAIL)
    gateway.reply = (409, {"code": "TENANT_SUSPENDED", "message": "x"})
    tenant.run('await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); emit(1);')
    gateway.reply = (422, {"code": "VALIDATION_ERROR", "message": "x"})
    tenant.run('await move("o2", "IN_TRANSIT"); await wakeDispatcher(pool); await dispatch(); emit(1);')
    assert [(r["status"], r["reason"]) for r in await tenant.rows()] == [
        ("suspended", "TENANT_SUSPENDED"), ("failed", "INVALID_RECIPIENT"),
    ]
    assert len(gateway.deliveries) == 2


async def test_an_unavailable_gateway_does_not_touch_the_transition(tenant, gateway) -> None:
    await tenant.order("o1", email=EMAIL)
    # Port 9 refuses connections.
    status = tenant.run(
        'const r = await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); emit(r.to_status);',
        gateway_url=GATEWAY_DOWN,
    )
    assert status == "IN_TRANSIT"
    [row] = await tenant.rows()
    assert (row["status"], row["attempts"], row["reason"]) == ("pending", 1, "PROVIDER_UNAVAILABLE")
    await tenant.connection.execute("UPDATE notification_delivery SET next_attempt_at = now()")
    tenant.run("await dispatch(); emit(1);")
    [sent] = gateway.deliveries
    # The same attempt is repeated, so the gateway can recognise it.
    assert (sent["delivery_id"], sent["attempt"]) == (str(row["id"]), 1)
    [row] = await tenant.rows()
    assert (row["status"], row["attempts"], row["reason"]) == ("sent", 1, None)


async def test_the_transition_does_not_wait_for_a_slow_gateway(tenant, gateway) -> None:
    await tenant.order("o1", email=EMAIL)
    gateway.delay = 1.5
    elapsed = tenant.run(
        'const start = Date.now(); await move("o1", "IN_TRANSIT"); const spent = Date.now() - start;'
        " await wakeDispatcher(pool); emit(spent);"
    )
    assert elapsed < 1000
    assert len(gateway.deliveries) == 1


async def test_outdated_and_foreign_deliveries_are_not_sent(tenant, gateway) -> None:
    await tenant.order("o1", email=EMAIL)
    await tenant.order("o2", email=EMAIL)
    test_event = await tenant.connection.fetchval(
        "INSERT INTO notification_event (type, dedupe_key, occurred_at)"
        " VALUES ('channel.test', 'test', now()) RETURNING id"
    )
    await tenant.connection.execute(
        "INSERT INTO notification_delivery (event_id, recipient_type, recipient_id, channel,"
        " status, expires_at) VALUES ($1, 'merchant', 'm', 'email', 'pending',"
        " now() + interval '1 day')",
        test_event,
    )
    # Two states while the gateway is down: only the last one is still true.
    tenant.run(
        'await move("o1", "IN_TRANSIT"); await move("o1", "DELIVERED"); await move("o2", "IN_TRANSIT");'
        " await wakeDispatcher(pool); emit(1);",
        gateway_url=GATEWAY_DOWN,
    )
    await tenant.connection.execute(
        "UPDATE notification_delivery d SET next_attempt_at = now(), lease_until = NULL"
        " FROM notification_event e WHERE e.id = d.event_id AND e.type LIKE 'order.%'"
    )
    await tenant.connection.execute(
        "UPDATE notification_delivery d SET expires_at = now() FROM notification_event e"
        " WHERE e.id = d.event_id AND e.order_id = 'o2'"
    )
    tenant.run("await dispatch(); emit(1);")
    result = {(r["order_id"], r["to_status"]): (r["status"], r["reason"]) for r in await tenant.rows()}
    assert result[("o1", "IN_TRANSIT")] == ("expired", "SUPERSEDED")
    assert result[("o1", "DELIVERED")] == ("sent", None)
    assert result[("o2", "IN_TRANSIT")] == ("expired", "TTL_EXCEEDED")
    assert result[(None, None)] == ("pending", None)
    assert len(gateway.deliveries) == 1


async def test_consumers_of_different_channels_are_not_joined(tenant) -> None:
    keys = tenant.run(f"""
const {{ identityKey }} = await load("services/notifications/recipients.ts");
const mail = {{ email: {json.dumps(EMAIL)} }};
emit([
  identityKey("a", "rappi", mail), identityKey("b", "rappi", {{ email: {json.dumps(EMAIL.upper())} }}),
  identityKey("a", "cabify", mail), identityKey("a", "rappi", {{ ...mail, external_id: "1" }}),
  identityKey("a", "rappi", null), identityKey("b", "rappi", null),
]);""")
    assert keys[0] == keys[1]
    assert len(set(keys)) == 5
    assert all(len(key) == 64 for key in keys)


async def test_output_has_no_contact_data(tenant, capfd) -> None:
    await tenant.order("o1", email=EMAIL)
    logs = tenant.run("""
const lines = [];
console.log = console.error = (line) => lines.push(line);
await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool);
emit(lines);""")
    text = "\n".join(logs)
    assert "notification_delivery" in text
    assert EMAIL not in text and "track.localhost" not in text
