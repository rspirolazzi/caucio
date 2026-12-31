"""The orders that a merchant sees."""

from __future__ import annotations

import pytest

from tests.node_helpers import MEDUSA_SRC
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

ITEMS = """
ALTER TABLE "order" ADD COLUMN version integer NOT NULL DEFAULT 1;
CREATE TABLE order_line_item (id text PRIMARY KEY, title text, unit_price numeric, metadata jsonb,
    deleted_at timestamptz);
CREATE TABLE order_item (id text PRIMARY KEY, order_id text, item_id text, version integer,
    quantity numeric, created_at timestamptz DEFAULT clock_timestamp(), deleted_at timestamptz);
DELETE FROM "order";
"""

ORDERS = """
const { GET: list } = await load("api/panel/orders/route.ts");
const { GET: filters } = await load("api/panel/orders/filters/route.ts");
const { GET: detail } = await load("api/panel/orders/[order_id]/route.ts");
const admin = await person("admin");
const token = await login(admin);
const ask = (query = {}) => call(list, asking(token, query));
const ids = async (query) => { const { status, body } = await ask(query); return status === 200 ? body.items.map((o) => o.id) : code({ status, body }); };
const open = (order_id, as = token) => call(detail, { headers: bearer(as), params: { order_id } });
const add = (id, more = {}) => {
  const row = { id, external_order_id: `R-${id}`, channel: "rappi", canonical_status: "CREATED", created_at: "2026-05-10T12:00:00Z", ...more };
  const names = Object.keys(row);
  return pool.query(`INSERT INTO "order" (${names.join()}) VALUES (${names.map((_, i) => `$${i + 1}`).join()})`, Object.values(row));
};
"""


@pytest.fixture
async def panel(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        yield lambda body: run_panel(url, ORDERS + body)


async def test_filters_together(panel) -> None:
    out = panel("""
await add("a", { created_at: "2026-05-10T12:00:00Z" });
await add("b", { channel: "glovo", canonical_status: "READY", created_at: "2026-05-11T12:00:00Z" });
await add("c", { canonical_status: "READY", created_at: "2026-05-12T12:00:00Z" });
await add("d", { canonical_status: "CANCELLED", created_at: "2026-05-13T12:00:00Z" });
// The Order module saved it and the ingestion has not finished.
await add("e", { channel: null });
emit({ all: await ids(), one: await ids({ status: "READY" }), several: await ids({ status: ["READY", "CANCELLED"] }),
  channel: await ids({ status: "READY", channel: "rappi" }),
  from: await ids({ from: "2026-05-12T12:00:00Z" }), to: await ids({ to: "2026-05-11T09:00:00-03:00" }),
  between: await ids({ from: "2026-05-11T00:00:00Z", to: "2026-05-13T00:00:00Z", status: "READY", q: "r-C" }),
  none: (await ask({ channel: "uber_eats" })).body, hidden: code(await open("e")) });""")
    assert out == {
        "all": ["d", "c", "b", "a"], "one": ["c", "b"], "several": ["d", "c", "b"],
        "channel": ["c"], "from": ["d", "c"], "to": ["a"], "between": ["c"],
        "none": {"items": [], "next_cursor": None}, "hidden": [404, "ORDER_NOT_FOUND"],
    }


async def test_search(panel) -> None:
    out = panel("""
const customer = (value) => ({ external_customer: JSON.stringify(value) });
await add("jose", customer({ name: "José Ñandú", email: "jose@x.test", document: "30111222" }));
await add("discount", customer({ name: "50% off", phone: "+54 11 5555-0000" }));
await add("under", { external_order_id: "A_1" });
await add("nobody", { external_order_id: "AB1" });
const out = {};
for (const q of ["jose", "NANDU", "josé ñ", "jose@x", "5555-0", "0%", "%%", "a_1", "r-disc", "30111222", "'; --"]) out[q] = await ids({ q });
emit(out);""")
    assert out == {
        "jose": ["jose"], "NANDU": ["jose"], "josé ñ": ["jose"], "jose@x": ["jose"],
        "5555-0": ["discount"], "0%": ["discount"], "%%": [], "a_1": ["under"],
        "r-disc": ["discount"], "30111222": [], "'; --": [],
    }


async def test_pages_do_not_repeat_nor_skip(panel) -> None:
    out = panel("""
// Half of them share the time, and the others differ by a microsecond.
for (let n = 0; n < 9; n++) await add(`o${n}`, { created_at: `2026-05-10T12:00:00.00000${n % 2 ? 0 : n}Z` });
const all = await ids();
const seen = [];
let cursor;
do {
  const { body } = await ask({ limit: "2", ...(cursor && { cursor }) });
  seen.push(...body.items.map((o) => o.id));
  cursor = body.next_cursor;
  await add(`new${seen.length}`, { created_at: "2026-06-01T00:00:00Z" });
} while (cursor);
emit([all, seen, (await ids()).length]);""")
    everything, seen, total = out
    assert len(everything) == 9 and seen == everything and total == 14


async def test_wrong_parameters(panel) -> None:
    out = panel("""
const wrong = [{ status: "a b" }, { status: Array(21).fill("A") }, { status: { a: "b" } }, { channel: "" }, { from: "2026-05-10" },
  { from: "2026-13-01T00:00:00Z" }, { to: ["2026-05-10T00:00:00Z", "x"] }, { q: "a" }, { q: " a " }, { q: "x".repeat(101) }, { q: ["ab", "cd"] },
  { q: "a\\0b" }, { limit: "0" }, { limit: "201" }, { limit: "1e1" }, { cursor: "x" }];
emit([await Promise.all(wrong.map(ids)), await ids({ limit: "200" }),
  await Promise.all(["", "x", "a'b", "a\\0", "x".repeat(300)].map(async (id) => code(await open(id))))]);""")
    assert out[0] == [[422, "INVALID_REQUEST"]] * 16
    assert out[1] == []
    assert out[2] == [[404, "ORDER_NOT_FOUND"]] * 5


async def test_the_filters_that_are_offered(panel) -> None:
    out = panel("""
const { createCatalogVersion } = await load("services/order-state-catalog.ts");
const empty = (await call(filters, { headers: bearer(token) })).body;
await add("a", { canonical_status: "IN_PREPARATION" });
await add("b", { channel: "glovo" });
await createCatalogVersion(pool, { client_request_id: "c", base_version: 1,
  states: [{ code: "CUSTOM_1", label: "En el horno", action: "replace", replaces_code: "IN_PREPARATION" }] }, "x");
await add("c", { canonical_status: "CUSTOM_1", state_catalog_version: 2 });
emit([empty, (await call(filters, { headers: bearer(token) })).body, (await ask()).body.items.map((o) => o.status.label)]);""")
    empty, offered, labels = out
    assert empty["channels"] == [] and len(empty["states"]) == 7
    assert offered["channels"] == ["glovo", "rappi"]
    codes = [state["code"] for state in offered["states"]]
    assert codes[:3] == ["CREATED", "CUSTOM_1", "READY"] and codes[-1] == "IN_PREPARATION"
    assert offered["states"][-1]["label"] == "En preparación"
    assert labels == ["En el horno", "Creado", "En preparación"]


async def test_the_detail(panel) -> None:
    out = panel("""
const { transitionOrder } = await load("services/order-state-transitions.ts");
const { insertCreationHistory, applyTransitionWithClient, withTransaction } = await load("services/order-state-transitions.ts");
await add("a", { external_total: "1234567890.10", external_currency: "ARS", raw_status: "cocinando", channel_status: "READY",
  external_created_at: "2026-05-10T11:59:00Z",
  external_customer: JSON.stringify({ external_id: "x9", name: " Ana ", email: "ana@x.test", phone: 1155, document: "30111222",
    address: { line1: "Calle 1" } }) });
await pool.query(`INSERT INTO order_line_item (id, title, unit_price, metadata) VALUES
  ('l1', 'Pizza', 10.5, '{"position": 0, "price_missing": false, "options": {"sin": "cebolla"}}'), ('l2', 'Agua', 0, '{"position": 1, "price_missing": true, "options": null}'),
  ('l3', 'Viejo', 0, '{}'), ('l4', 'Quitado', 1, '{}')`);
await pool.query(`INSERT INTO order_item (id, order_id, item_id, version, quantity, deleted_at) VALUES
  ('i2', 'a', 'l2', 1, 1, NULL), ('i1', 'a', 'l1', 1, 2, NULL), ('i3', 'a', 'l3', 1, 1, NULL), ('i4', 'a', 'l4', 1, 1, now())`);
const row = { id: "a", canonical_status: "CREATED", state_catalog_version: 1, channel: "rappi" };
await withTransaction(pool, async (client) => {
  await insertCreationHistory(client, row, { channel: "rappi", eventId: "e1" });
  await applyTransitionWithClient(client, row, "IN_PREPARATION", { actor: { type: "system", id: "system" }, channel: "rappi", eventId: "e1" });
});
const gone = await person("write");
await transitionOrder(pool, "a", "READY", { actor: { type: "user", id: gone } });
await transitionOrder(pool, "a", "IN_TRANSIT", { actor: { type: "user", id: "person-1@x.test" } });
await pool.query("UPDATE panel_user SET revoked_at = now() WHERE id = $1", [gone]);
const { body } = await open("a");
const reader = await open("a", await login(await person("read")));
await transitionOrder(pool, "a", "DELIVERED", { actor: { type: "user", id: admin } });
await add("empty", { external_customer: "null" });
emit([body, reader.body.next_states, (await open("a")).body.next_states, (await open("empty")).body]);""")
    body, reader, closed, empty = out
    assert body["reference"] == "R-a" and body["total"] == "1234567890.10"
    assert body["customer_name"] == body["customer"]["name"] == "Ana"
    assert body["customer"] == {
        "id": None, "name": "Ana", "email": "ana@x.test", "phone": "1155",
        "address": {"line1": "Calle 1"},
    }
    assert "30111222" not in str(body)
    assert body["items"] == [
        {"id": None, "title": "Pizza", "quantity": 2, "unit_price": "10.5", "options": {"sin": "cebolla"}},
        {"id": None, "title": "Agua", "quantity": 1, "unit_price": None, "options": None},
        {"id": None, "title": "Viejo", "quantity": 1, "unit_price": "0", "options": None},
    ]
    assert body["channel_status"] == {"code": "READY", "label": "Listo / Preparado"}
    assert (body["raw_status"], body["status_unknown"], body["needs_review"]) == (
        "cocinando", False, False,
    )
    assert body["channel_created_at"] == "2026-05-10T11:59:00.000Z"
    assert [state["code"] for state in body["next_states"]] == ["DELIVERED", "CANCELLED", "FAILED"]
    assert reader == closed == []
    assert [(e["from"] and e["from"]["code"], e["to"]["code"], e["author"], e["source"])
            for e in body["history"]] == [
        (None, "CREATED", None, "rappi"), ("CREATED", "IN_PREPARATION", None, "rappi"),
        ("IN_PREPARATION", "READY", "person-2@x.test", "panel"),
        ("READY", "IN_TRANSIT", "person-1@x.test", "panel"),
    ]
    for name in ("customer", "customer_name", "total", "currency", "channel_status", "raw_status"):
        assert empty[name] is None, name
    assert empty["items"] == empty["history"] == []


async def test_which_orders_need_a_review(panel) -> None:
    out = panel("""
const cases = {
  normal: {}, behind: { canonical_status: "READY", channel_status: "IN_PREPARATION" },
  unknown: { status_mapping_missing: true },
  cancelled_there: { canonical_status: "DELIVERED", channel_status: "CANCELLED" },
  failed_there: { canonical_status: "CANCELLED", channel_status: "FAILED" },
  cancelled_both: { canonical_status: "CANCELLED", channel_status: "CANCELLED" },
  cancelled_here: { canonical_status: "CANCELLED", channel_status: "IN_PREPARATION" },
  goes_on: { canonical_status: "CANCELLED", channel_status: "READY", channel_moved_after_close: true },
};
for (const id in cases) await add(id, cases[id]);
emit((await ask()).body.items.filter((o) => o.needs_review).map((o) => o.id).sort());""")
    assert out == ["cancelled_there", "failed_there", "goes_on", "unknown"]


async def test_over_http_nothing_is_sent_again_without_changes(panel) -> None:
    out = panel("""
const MEDUSA = "MEDUSA_ROOT/";
const { createServer } = await import("node:http");
const { createRequire: from } = await import("node:module");
const express = from(MEDUSA)("express");
const app = express();
app.get("/orders", list);
const server = createServer(app).listen(0, "127.0.0.1");
await new Promise((ready) => server.once("listening", ready));
const get = (path, headers = {}) => fetch(`http://127.0.0.1:${server.address().port}/orders${path}`,
  { headers: { ...bearer(token), "cache-control": "max-age=0", ...headers } });
await add("a");
await add("b", { canonical_status: "READY" });
const search = { "x-search": "r-" };
const first = await get("?status=CREATED&status=READY", search);
const version = { ...search, "if-none-match": first.headers.get("etag") };
const again = await get("?status=CREATED&status=READY", version);
await pool.query(`UPDATE "order" SET canonical_status = 'READY' WHERE id = 'a'`);
const changed = await get("?status=CREATED&status=READY", version);
emit([(await first.json()).items.length, again.status, (await again.text()).length, changed.status]);
""".replace("MEDUSA_ROOT", MEDUSA_SRC.as_uri()))
    assert out == [2, 304, 0, 200]
