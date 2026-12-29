"""The buyers of a merchant, from the orders that they made."""

from __future__ import annotations

import pytest

from tests.contract.test_user_panel_orders import ITEMS
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

CUSTOMERS = """
const { attachConsumer } = await load("services/notifications/recipients.ts");
const { withTransaction } = await load("services/order-state-transitions.ts");
const { GET: LIST } = await load("api/panel/customers/route.ts");
const { GET: OPEN } = await load("api/panel/customers/[customer_id]/route.ts");
const { GET: ORDER } = await load("api/panel/orders/[order_id]/route.ts");
const token = await login(await person("read"));
const list = (query = {}) => call(LIST, asking(token, query));
const names = async (q) => (await list({ q })).body.items.map(({ name }) => name).sort();
const open = (customer_id) => call(OPEN, { headers: bearer(token), params: { customer_id } });
const customerOf = async (order_id) => (await call(ORDER, { headers: bearer(token), params: { order_id } })).body.customer;
let minute = 0;
// As the ingestion does.
const add = async (id, customer, channel = "rappi") => {
  await pool.query(`INSERT INTO "order" (id, external_order_id, channel, external_customer, created_at, canonical_status)
    VALUES ($1, 'R-' || $1, $2, $3, '2026-05-10T12:00:00Z'::timestamptz + $4 * interval '1 minute', 'CREATED')`, [id, channel, customer, ++minute]);
  return withTransaction(pool, (client) => attachConsumer(client, { id, channel, customer }));
};
"""


@pytest.fixture
async def panel(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        yield lambda body: run_panel(url, CUSTOMERS + body)


async def test_one_for_each_person_and_channel(panel) -> None:
    out = panel("""
const ana = { external_id: "7", name: "Ana", email: "ana@old.test", phone: "+5491155550000", document: "30111222" };
await add("a1", ana);
await add("b1", { email: "beto@x.test", name: "Beto" });
await add("a2", { external_id: "7", name: " Ana Pérez ", email: "ana@new.test" });
await add("a3", ana, "glovo");
emit((await list()).body);""")
    assert out["next_cursor"] is None
    for item in out["items"]:
        assert set(item) == {
            "id", "name", "email", "phone", "channel", "order_count", "last_order_at",
        }
    assert [(i["name"], i["channel"], i["order_count"], i["last_order_at"]) for i in out["items"]] == [
        ("Ana", "glovo", 1, "2026-05-10T12:04:00.000Z"),
        ("Ana Pérez", "rappi", 2, "2026-05-10T12:03:00.000Z"),
        ("Beto", "rappi", 1, "2026-05-10T12:02:00.000Z"),
    ]
    # What the last order says, and what only an older one had.
    assert (out["items"][1]["email"], out["items"][1]["phone"]) == ("ana@new.test", "+5491155550000")
    assert out["items"][2]["phone"] is None
    assert "30111222" not in str(out)


async def test_opening_one_shows_its_orders(panel) -> None:
    out = panel("""
const id = await add("a1", { external_id: "7", name: "Ana", document: "30111222" });
await add("b1", { external_id: "8", name: "Beto" });
await add("a2", { external_id: "7", name: "Ana" });
const { body } = await open(id);
for (let i = 0; i < 60; i++) await add(`m${i}`, { external_id: "9", name: "Mucho" });
const many = (await open((await list({ q: "mucho" })).body.items[0].id)).body;
await pool.query(`UPDATE "order" SET channel = NULL WHERE id = 'b1'`);
emit({ body, id, linked: (await customerOf("a1")).id, many: [many.order_count, many.orders.length, many.orders[0].id],
  missing: [code(await open("00000000-0000-4000-8000-000000000000")), code(await open("x")), code(await open("7"))],
  unfinished: await names("beto") });""")
    body = out["body"]
    assert (body["id"], body["order_count"]) == (out["id"], 2)
    assert [order["reference"] for order in body["orders"]] == ["R-a2", "R-a1"]
    assert body["orders"][0]["status"] == {"code": "CREATED", "label": "Creado"}
    assert "30111222" not in str(body)
    assert out["linked"] == out["id"]
    assert out["many"] == [60, 50, "m59"]
    assert out["missing"] == [[404, "CUSTOMER_NOT_FOUND"]] * 3
    assert out["unfinished"] == []


async def test_an_order_without_data_is_not_a_customer(panel) -> None:
    out = panel("""
const ids = [await add("none", null), await add("empty", {}), await add("blank", { name: " ", email: " ", phone: "" }),
  await add("name", { name: "Solo nombre" }), await add("document", { document: "30111222" })];
const linked = [];
for (const id of ["none", "empty", "blank", "name", "document"]) linked.push((await customerOf(id))?.id ?? null);
const opened = [];
for (const id of ids) opened.push((await open(id)).status);
// Not enough to be notified, but somebody can call.
await add("local", { name: "Local", phone: "1155" });
emit({ ids: ids.every(Boolean), linked, opened, items: (await list()).body.items.map(({ name }) => name), found: await names("solo") });""")
    # The notifications do need one for each order.
    assert out["ids"] is True
    assert out["linked"] == [None] * 5 and out["opened"] == [404] * 5
    assert out["items"] == ["Local"] and out["found"] == []


async def test_the_search(panel) -> None:
    out = panel("""
await add("1", { external_id: "1", name: "José Núñez", email: "Pepe_N@x.test", phone: "+54 9 11 5555-0000" });
await add("2", { external_id: "2", name: "Ana 100%", email: "ana@y.test", phone: "+5491144440000" });
await add("3", { external_id: "2", name: "Ana 100%", phone: "+5491133330000" });
await add("4", { external_id: "4", phone: "+5493415556677" });
const found = { broken: code(await call(LIST, { headers: { ...bearer(token), "x-search": "%E0%A4%A" } })) };
for (const q of ["jose nunez", "NÚÑEZ", "pepe_n", "x.test", "1155550000", "11 5555", "(11) 4444-0000", "3333", "%", "0%", "a_a", "R-1", "zz", "+-"])
  found[q] = q.length > 1 ? await names(q) : code(await list({ q }));
emit(found);""")
    jose, ana = ["José Núñez"], ["Ana 100%"]
    assert out == {
        "jose nunez": jose, "NÚÑEZ": jose, "pepe_n": jose, "x.test": jose,
        "1155550000": jose, "11 5555": jose, "(11) 4444-0000": ana, "3333": ana,
        "broken": [422, "INVALID_REQUEST"], "%": [422, "INVALID_REQUEST"], "0%": ana, "a_a": [], "R-1": [], "zz": [], "+-": [],
    }


async def test_every_page(panel) -> None:
    out = panel("""
for (let i = 0; i < 7; i++) await add(`o${i}`, { external_id: String(i), name: `N${i}` });
// Several with the same date.
await pool.query(`UPDATE "order" SET created_at = '2026-05-10T12:00:00.123456Z' WHERE id IN ('o1', 'o2', 'o3', 'o4')`);
const seen = [];
let cursor;
do {
  const { body } = await list({ limit: "2", ...(cursor && { cursor }) });
  seen.push(...body.items.map(({ name }) => name));
  cursor = body.next_cursor;
} while (cursor);
const bad = [{ limit: "101" }, { limit: "0" }, { cursor: "x" }, { q: "a" }, { q: ["ab", "cd"] },
  { cursor: Buffer.from(JSON.stringify(["2026-05-10T12:00:00.000000Z", "o1"])).toString("base64url") }];
const rejected = [];
for (const query of bad) rejected.push(code(await list(query)));
emit({ seen, rejected });""")
    assert out["seen"][:2] == ["N6", "N5"] and sorted(out["seen"]) == [f"N{i}" for i in range(7)]
    assert out["rejected"] == [[422, "INVALID_REQUEST"]] * 6
