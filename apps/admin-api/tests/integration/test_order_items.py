"""An order that arrives again keeps exactly the items of the last payload."""

from __future__ import annotations

import json

import pytest

from tests.node_helpers import run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

# Columns of the Order module that the service reads.
TABLES = """
ALTER TABLE "order" ADD COLUMN version integer NOT NULL DEFAULT 1;
CREATE TABLE order_line_item (id text PRIMARY KEY, title text, unit_price numeric, metadata jsonb,
    deleted_at timestamptz);
CREATE TABLE order_item (id text PRIMARY KEY, order_id text, item_id text, version integer,
    quantity numeric, created_at timestamptz DEFAULT clock_timestamp(), deleted_at timestamptz);
"""

# The same methods as the Order module. updateOrders rejects items, as the real one does.
ORDERS = """
const pool = database(URL);
const { upsertIngestedOrder } = await load("services/order-ingestion.ts");
let next = 0;
const insert = async (orderId, items) => {
  for (const item of items) {
    const id = `${process.pid}-${next++}`;
    await pool.query(`INSERT INTO order_line_item VALUES ($1, $2, $3, $4)`,
      [`li-${id}`, item.title, item.unit_price, item.metadata]);
    await pool.query(`INSERT INTO order_item (id, order_id, item_id, version, quantity)
      VALUES ($1, $2, $3, 1, $4)`, [`oi-${id}`, orderId, `li-${id}`, item.quantity]);
  }
};
const remove = (table) => (ids) =>
  pool.query(`UPDATE ${table} SET deleted_at = now() WHERE id = ANY ($1)`, [ids]);
const orders = {
  createOrders: async (data) => {
    await pool.query(`INSERT INTO "order" (id) VALUES ('o1')`);
    await insert("o1", data.items);
    return { id: "o1" };
  },
  updateOrders: async (id, data) => { if (data.items) throw new Error("items are not accepted"); },
  createOrderLineItems: insert,
  updateOrderLineItems: async (id, item) => {
    await pool.query(`UPDATE order_line_item SET title = $2, unit_price = $3, metadata = $4 WHERE id = $1`,
      [id, item.title, item.unit_price, item.metadata]);
    await pool.query(`UPDATE order_item SET quantity = $2 WHERE item_id = $1`, [id, item.quantity]);
  },
  deleteOrderItems: remove("order_item"),
  deleteOrderLineItems: remove("order_line_item"),
};
const send = (event_id, items) => upsertIngestedOrder(orders, pool, {
  channel: "rappi", external_order_id: "R-1", event_id, status: "CREATED", raw_status: "x",
  mapping_missing: false, items,
});
"""


def item(number: int, title: str, quantity: int = 1, unit_price: int = 10) -> dict:
    return {"external_item_id": f"i{number}", "title": title, "quantity": quantity,
            "unit_price": unit_price}


@pytest.fixture
async def ingest(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(TABLES)

        async def run(body: str) -> list[tuple]:
            run_medusa(ORDERS.replace("URL", json.dumps(url)) + body + "\nemit(1);", {})
            rows = await connection.fetch(
                "SELECT title, quantity::int, unit_price::int FROM order_item d"
                " JOIN order_line_item i ON i.id = d.item_id"
                " WHERE d.deleted_at IS NULL AND i.deleted_at IS NULL ORDER BY title"
            )
            return [tuple(row) for row in rows]

        run.connection = connection
        yield run


async def test_items_are_updated_added_and_removed(ingest) -> None:
    first = json.dumps([item(1, "Pizza"), item(2, "Soda", 2)])
    second = json.dumps([item(1, "Pizza grande", 3, 12), item(3, "Postre", 1, 5)])
    both = [("Pizza", 1, 10), ("Soda", 2, 10)]
    assert await ingest(f'await send("e1", {first});') == both
    assert await ingest(f'await send("e1", {first});') == both
    assert await ingest(f'await send("e2", {second});') == [("Pizza grande", 3, 12), ("Postre", 1, 5)]
    # Some events only tell the status.
    assert len(await ingest('await send("e3", []);')) == 2


async def test_equal_external_ids_keep_every_item(ingest) -> None:
    items = json.dumps([item(1, "A"), item(1, "B")])
    assert await ingest(f'await send("e1", {items}); await send("e2", {items});') == [
        ("A", 1, 10), ("B", 1, 10),
    ]


async def test_repeated_events_at_the_same_time_do_not_duplicate_items(ingest) -> None:
    items = json.dumps([item(1, "Pizza"), item(2, "Soda")])
    found = await ingest(
        f'await send("e1", [{json.dumps(item(1, "Pizza"))}]);'
        f" await Promise.all([1, 2, 3, 4].map(() => send(\"e2\", {items})));"
    )
    assert found == [("Pizza", 1, 10), ("Soda", 1, 10)]


async def test_options_and_missing_prices_are_kept(ingest) -> None:
    items = json.dumps([
        {"external_item_id": "i1", "title": "A", "quantity": 1, "options": {"sin": ["cebolla"]}},
        {"external_item_id": "i2", "title": "B", "quantity": 1, "unit_price": 0},
    ])
    metadata = "SELECT metadata FROM order_line_item WHERE deleted_at IS NULL ORDER BY title"

    async def found() -> list[tuple]:
        rows = [json.loads(row[0]) for row in await ingest.connection.fetch(metadata)]
        # In the order of the channel, that the panel follows.
        assert [row["position"] for row in rows] == [0, 1]
        return [(row["options"], row["price_missing"]) for row in rows]

    await ingest(f'await send("e1", {items});')
    assert await found() == [({"sin": ["cebolla"]}, True), (None, False)]
    # The price arrives later.
    priced = json.dumps([item(1, "A"), item(2, "B")])
    await ingest(f'await send("e2", {priced});')
    assert await found() == [(None, False), (None, False)]


async def test_what_an_event_does_not_have_keeps_its_value(ingest) -> None:
    order = """SELECT external_total::text, external_currency, external_customer->>'name'
                 FROM "order" WHERE id = 'o1'"""
    send = """
const report = (event_id, more) => upsertIngestedOrder(orders, pool, {
  channel: "rappi", external_order_id: "R-1", event_id, status: "CREATED", raw_status: "x",
  mapping_missing: false, ...more });
"""
    await ingest(send + 'await report("e1", {});')
    assert tuple(await ingest.connection.fetchrow(order)) == (None, None, None)
    await ingest(send + 'await report("e2", { total: 10.5, currency: "ars", customer: { name: "Ana" } });')
    await ingest(send + 'await report("e3", {});')
    assert tuple(await ingest.connection.fetchrow(order)) == ("10.50", "ARS", "Ana")
