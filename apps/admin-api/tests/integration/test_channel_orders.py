"""What an order of a real channel adds to the ingestion, with PostgreSQL."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from tests.integration.test_order_items import ORDERS, TABLES
from tests.node_helpers import ROOT, run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

FULL = {
    "channel": "rappi", "external_order_id": "R-1", "event_id": "e1", "status": "CREATED",
    "raw_status": "new_order", "mapping_missing": False, "mapping_version": "rappi-v1",
    "channel_contract": "rappi-v1", "updated_at": "2026-05-10T12:00:00Z",
    "respond_by": "2026-05-10T12:04:00Z", "total": 100, "currency": "ARS",
    "customer": {"name": "Ana", "phone": "+5491155550000"},
    "items": [{"external_item_id": "i1", "title": "Pizza", "quantity": 1, "unit_price": 100}],
    "fulfilment": {"pickup_code": "77", "delivery_by": "channel", "collect_amount": 50},
}


def full(**changes) -> dict:
    return {**FULL, **changes}


def event(name: str, status: str | None = None, minute: int = 5, **changes) -> dict:
    return {
        "channel": "rappi", "external_order_id": "R-1", "event_id": name, "status": status,
        "raw_status": name, "mapping_missing": False, "mapping_version": "rappi-v1",
        "channel_contract": "rappi-v1", "partial": True,
        "updated_at": f"2026-05-10T12:{minute:02d}:00Z", **changes,
    }


@pytest.fixture
async def tenant(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(TABLES)

        class Tenant:
            db = connection

            @staticmethod
            def run(body: str):
                return run_medusa(ORDERS.replace("URL", json.dumps(url)) + body)

            def send(self, *payloads: dict, together: bool = False) -> list[dict]:
                step = "upsertIngestedOrder(orders, pool, payload)"
                body = (
                    f"await Promise.all(list.map((payload) => {step}))"
                    if together
                    else f"await list.reduce(async (all, payload) => [...await all, await {step}], [])"
                )
                return self.run(f"const list = {json.dumps(payloads)};\nemit({body});")

            async def order(self) -> dict:
                row = dict(await connection.fetchrow("""SELECT * FROM "order" WHERE id = 'o1'"""))
                row["fulfilment"] = json.loads(row["fulfilment"] or "null")
                return row

            async def kinds(self) -> list[str]:
                rows = await connection.fetch("SELECT type FROM notification_event")
                return [row["type"] for row in rows]

        yield Tenant()


async def test_the_new_data_is_stored(tenant) -> None:
    channel_item = {"_id": "x", "pricing": {"unit_price": 13.25}}
    items = [{**FULL["items"][0], "channel_item": channel_item}]
    assert tenant.send(full(items=items))[0]["created"] is True
    row = await tenant.order()
    assert row["channel_contract"] == "rappi-v1" and row["fulfilment"] == FULL["fulfilment"]
    assert row["respond_by"] == datetime(2026, 5, 10, 12, 4, tzinfo=UTC)
    metadata = json.loads(await tenant.db.fetchval("SELECT metadata FROM order_line_item"))
    assert metadata["channel_item"] == channel_item

    # What was fixed at the creation stays, and an amount already paid is not collected.
    tenant.send(full(event_id="e2", updated_at="2026-05-10T12:01:00Z", channel_contract="other",
                     respond_by=None, fulfilment={"pickup_code": "78"}))
    row = await tenant.order()
    assert row["channel_contract"] == "rappi-v1" and row["respond_by"] is not None
    assert row["fulfilment"] == {"pickup_code": "78"}


@pytest.mark.parametrize("channel", ["rappi", "pedidosya"])
async def test_the_examples_of_the_channels_are_accepted(tenant, channel) -> None:
    path = ROOT / "automation/n8n/channels" / channel / "fixtures/published-order.json"
    order = json.loads(path.read_text("utf-8"))["expected"]
    [result] = tenant.send(order)
    assert result["created"] and result["status"] == "CREATED"
    row = await tenant.order()
    assert float(row["external_total"]) == order["total"]
    assert row["fulfilment"] == order["fulfilment"]


async def test_two_notices_create_the_same_order_at_once(tenant) -> None:
    """The cancellation cannot wait for Convoy to try again: it is shown as a new order."""
    cancelled = full(
        event_id="e2", status="CANCELLED", raw_status="CANCELLED",
        updated_at="2026-05-10T12:00:01Z",
    )
    results = tenant.run(f"""
let created = 0, both;
const wait = new Promise((done) => {{ both = done; }});
const removed = [];
orders.createOrders = async (data) => {{
  const id = `o${{++created}}`;
  await pool.query(`INSERT INTO "order" (id) VALUES ($1)`, [id]);
  await insert(id, data.items);
  if (created === 2) both();
  await wait;
  return {{ id }};
}};
orders.deleteOrders = async (id) => {{
  removed.push(id);
  await pool.query(`DELETE FROM "order" WHERE id = $1`, [id]);
}};
const list = {json.dumps([full(), cancelled])};
const done = await Promise.all(list.map((payload) => upsertIngestedOrder(orders, pool, payload)));
emit([done.map(({{ order_id }}) => order_id), created, removed.length]);""")
    ids, created, removed = results
    # Both tried to create it, and only one stayed.
    assert ids[0] == ids[1] and (created, removed) == (2, 1)
    rows = await tenant.db.fetch(
        """SELECT canonical_status, raw_status FROM "order" WHERE external_order_id = 'R-1'"""
    )
    assert [tuple(row) for row in rows] == [("CANCELLED", "CANCELLED")]


async def test_an_event_waits_for_its_order(tenant) -> None:
    secret = {"customer": {"name": "Persona-Secreta"}, "items": FULL["items"], "total": 5}
    ready = event("ready", "READY", 6, fulfilment={"courier": "x"})
    waiting = tenant.send(ready, event("taken", "IN_PREPARATION", 5, **secret), ready)
    assert [result["order_id"] for result in waiting] == [None] * 3
    kept = [row[0] for row in await tenant.db.fetch("SELECT payload FROM channel_early_event")]
    assert len(kept) == 2 and "Persona" not in "".join(kept) and "Pizza" not in "".join(kept)

    [result] = tenant.send(full())
    assert (result["created"], result["status"]) == (True, "READY")
    row = await tenant.order()
    assert (row["raw_status"], row["channel_status"]) == ("ready", "READY")
    assert row["fulfilment"] == {**FULL["fulfilment"], "courier": "x"}
    steps = await tenant.db.fetch(
        "SELECT to_status, event_id FROM order_status_history WHERE order_id = 'o1' ORDER BY id"
    )
    assert {tuple(step) for step in steps} == {
        ("CREATED", "e1"), ("IN_PREPARATION", "taken"), ("READY", "ready"),
    }
    assert "order.created" in await tenant.kinds()
    assert await tenant.db.fetchval("SELECT count(*) FROM channel_early_event") == 0


async def test_an_order_that_was_already_cancelled_is_not_a_new_order(tenant) -> None:
    cancelled = event("cancel", "CANCELLED", fulfilment={"cancelled_by": "customer"})
    unknown = event("strange", None, 6, mapping_missing=True)
    tenant.send(cancelled, unknown, full())
    row = await tenant.order()
    assert row["canonical_status"] == "CANCELLED"
    assert row["fulfilment"]["cancelled_by"] == "customer"
    assert "order.created" not in await tenant.kinds()
    assert await tenant.db.fetchval("SELECT raw_status FROM order_ingestion_alert") == "strange"
    # A whole order that arrives later does not forget who cancelled it.
    tenant.send(full(event_id="e9", updated_at="2026-05-10T13:00:00Z"))
    assert (await tenant.order())["fulfilment"] == {
        **FULL["fulfilment"], "cancelled_by": "customer",
    }


async def test_an_order_and_its_events_at_the_same_time(tenant) -> None:
    results = tenant.send(
        event("taken", "IN_PREPARATION", 5), full(), event("ready", "READY", 6), together=True
    )
    assert sum(result["created"] for result in results) == 1
    assert (await tenant.order())["canonical_status"] == "READY"
    assert await tenant.db.fetchval("SELECT count(*) FROM channel_early_event") == 0


async def test_an_event_without_effect_keeps_the_status_of_the_channel(tenant) -> None:
    results = tenant.send(full(), event("taken", "IN_PREPARATION"), event("courier", None, 6))
    assert results[-1]["mapping_alert_id"] is None
    row = await tenant.order()
    assert (row["raw_status"], row["channel_status"], row["canonical_status"]) == (
        "courier", "IN_PREPARATION", "IN_PREPARATION",
    )
    assert row["status_mapping_missing"] is False
    # An unknown one does ask for a review.
    [result] = tenant.send(event("strange", None, 7, mapping_missing=True))
    assert result["mapping_alert_id"]
    assert (await tenant.order())["status_mapping_missing"] is True


async def test_a_modified_order_and_a_late_notice(tenant) -> None:
    changed = [{**FULL["items"][0], "title": "Pizza grande"},
               {"external_item_id": "i2", "title": "Soda", "quantity": 2, "unit_price": 10}]
    titles = """SELECT i.title FROM order_item d JOIN order_line_item i ON i.id = d.item_id
                 WHERE d.deleted_at IS NULL AND i.deleted_at IS NULL ORDER BY 1"""
    tenant.send(
        full(),
        full(event_id="e2", status="IN_PREPARATION", updated_at="2026-05-10T12:05:00Z", total=120,
             items=changed),
        # Convoy tries again one that is older.
        full(event_id="e1b", updated_at="2026-05-10T12:01:00Z", total=100),
    )
    row = await tenant.order()
    assert (int(row["external_total"]), row["canonical_status"], row["channel_status"]) == (
        120, "IN_PREPARATION", "IN_PREPARATION",
    )
    assert [item[0] for item in await tenant.db.fetch(titles)] == ["Pizza grande", "Soda"]
    # Unless it moves the order forward.
    tenant.send(event("handed", "IN_TRANSIT", 2))
    row = await tenant.order()
    assert (row["canonical_status"], row["raw_status"]) == ("IN_TRANSIT", "new_order")


@pytest.mark.parametrize(
    ("changes", "noticed"),
    [
        ({}, False),
        ({"total": 120}, True),
        ({"items": [{**FULL["items"][0], "quantity": 2}]}, True),
        ({"items": [{**FULL["items"][0], "options": {"sin": ["sal"]}}]}, True),
        ({"items": [{**FULL["items"][0], "external_item_id": "i2"}]}, True),
        # It is already another notice.
        ({"total": 120, "status": "CANCELLED"}, False),
    ],
)
async def test_a_change_after_accepting_it_is_noticed(tenant, changes, noticed) -> None:
    await tenant.db.execute(
        "INSERT INTO panel_user (email, role, password_hash) VALUES ('a@b.test', 'write', 'x')"
    )
    first = full(event_id="e2", updated_at="2026-05-10T12:05:00Z", total=100)
    later = full(event_id="e3", status="IN_PREPARATION", updated_at="2026-05-10T12:06:00Z")
    changed = {**later, "event_id": "e4", "updated_at": "2026-05-10T12:07:00Z", **changes}
    # Before accepting it, and again with the same event.
    tenant.send(full(total=90), first, later, changed, changed)
    found = await tenant.db.fetch("""SELECT d.channel, e.processed_at IS NOT NULL AS closed
        FROM notification_event e JOIN notification_delivery d ON d.event_id = e.id
       WHERE e.type = 'order.modified'""")
    assert [tuple(row) for row in found] == [("in_app", True)] * noticed


async def test_a_hidden_buyer_is_nobody_to_notify(tenant) -> None:
    tenant.send(full(customer={"name": "Ana"}))
    count = "SELECT count(*) FROM notification_consumer"
    assert await tenant.db.fetchval(count) == 0
    # The merchant can still share the order.
    link = tenant.run("""
const { issueTrackingLink } = await load("services/notifications/tracking-links.ts");
emit(await issueTrackingLink(pool, { secret: "s", slug: "uno", baseUrl: "https://t.test" }, "o1"));
""")
    assert link["url"].startswith("https://t.test")
    assert await tenant.db.fetchval(count) == 1


async def test_an_order_of_the_test_format_is_the_same_as_before(tenant) -> None:
    new = ("channel_contract", "respond_by", "fulfilment", "updated_at")
    old = {key: value for key, value in FULL.items() if key not in new}
    old["customer"] = {"name": "Ana"}
    tenant.send(old, {**old, "event_id": "e2", "status": None, "raw_status": "x",
                      "mapping_missing": True})
    row = await tenant.order()
    assert [row[key] for key in new[:3]] == [None, None, None]
    assert row["channel_status"] is None
    assert await tenant.db.fetchval("SELECT count(*) FROM notification_consumer") == 1


async def test_events_whose_order_never_arrives_are_deleted_and_told(tenant) -> None:
    tenant.send(event("a"), event("b"), event("c", external_order_id="R-2"),
                event("d", external_order_id="R-3"))
    await tenant.db.execute(
        "UPDATE channel_early_event SET received_at = now() - interval '8 days'"
        " WHERE external_order_id <> 'R-3'"
    )
    result = tenant.run("""
const { applyRetention } = await load("services/notifications/retention.ts");
emit(await applyRetention(pool));
""")
    assert result["orphans"] == 2
    left = await tenant.db.fetch("SELECT external_order_id FROM channel_early_event")
    assert [row[0] for row in left] == ["R-3"]
    payload = json.loads(await tenant.db.fetchval(
        "SELECT payload FROM notification_event WHERE type = 'ingestion.failed'"
    ))
    assert payload == {"sales_channel": "rappi", "reason": "ORDER_NOT_RECEIVED", "count": 2}


async def test_the_panel_shows_what_the_channel_told(tenant) -> None:
    show = """
const { listOrders, loadOrder } = await load("services/panel/orders.ts");
const query = { statuses: [], channels: ["rappi"], from: null, to: null, search: "R-1", limit: 5, cursor: null };
emit([(await listOrders(pool, query)).items[0], await loadOrder(pool, "o1", "write")]);
"""
    when = "2026-05-10T15:00:00.000Z"
    fulfilment = {**FULL["fulfilment"], "scheduled_for": when}
    tenant.send(full(fulfilment=fulfilment))
    summary, detail = tenant.run(show)
    for order in (summary, detail):
        assert (order["respond_by"], order["scheduled_for"]) == ("2026-05-10T12:04:00.000Z", when)
    assert "fulfilment" not in summary and detail["fulfilment"] == fulfilment
    # Nobody has to answer it any more.
    tenant.send(event("taken", "IN_PREPARATION"))
    assert [order["respond_by"] for order in tenant.run(show)] == [None, None]
