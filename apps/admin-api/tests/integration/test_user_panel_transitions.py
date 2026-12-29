"""A person changes the state of an order."""

from __future__ import annotations

import pytest

from tests.contract.test_user_panel_orders import ITEMS, ORDERS
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

CHANGES = ORDERS + """
const { randomUUID } = await import("node:crypto");
const { POST: change } = await load("api/panel/orders/[order_id]/transitions/route.ts");
const send = (order_id, body, as = token) => call(change, { method: "POST", headers: bearer(as), params: { order_id }, body });
const move = (id, from_status, to_status, { as = token, key = randomUUID() } = {}) =>
  send(id, { from_status, to_status, idempotency_key: key }, as);
const next = ({ body }) => body.next_states.map((state) => state.code);
const steps = async (id) => (await pool.query(
  "SELECT to_status FROM order_status_history WHERE order_id = $1 ORDER BY occurred_at, id", [id])).rows.map((r) => r.to_status);
const events = async (id) => (await pool.query(
  "SELECT type, to_status FROM notification_event WHERE order_id = $1 ORDER BY occurred_at", [id])).rows.map((r) => [r.type, r.to_status]);
"""


@pytest.fixture
async def panel(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        yield lambda body: run_panel(url, CHANGES + body)


async def test_from_created_to_delivered(panel) -> None:
    out = panel("""
await add("a");
const writer = await person("write");
const as = await login(writer);
const answers = [];
let from = "CREATED";
for (const to of ["IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED"]) {
  const answer = await move("a", from, to, { as });
  answers.push([answer.status, answer.body.status.code, next(answer)]);
  from = to;
}
const { body } = await open("a");
emit([answers, body.history.map((e) => [e.to.code, e.author, e.source]), await events("a"),
  code(await move("a", "DELIVERED", "CANCELLED", { as }))]);""")
    answers, history, events, closed = out
    closures = ["CANCELLED", "FAILED"]
    assert answers == [
        [200, "IN_PREPARATION", ["READY", *closures]], [200, "READY", ["IN_TRANSIT", *closures]],
        [200, "IN_TRANSIT", ["DELIVERED", *closures]], [200, "DELIVERED", []],
    ]
    codes = ["IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED"]
    assert history == [[code, "person-2@x.test", "panel"] for code in codes]
    # One event for each change: the buyer is notified once.
    assert events == [["order.status_changed", code] for code in codes]
    assert closed == [422, "INVALID_STATE_TRANSITION"]


async def test_only_the_steps_of_the_version_of_the_order(panel) -> None:
    out = panel("""
const { createCatalogVersion } = await load("services/order-state-catalog.ts");
await add("first");
await createCatalogVersion(pool, { client_request_id: "c", base_version: 1,
  states: [{ code: "CUSTOM_1", label: "En el horno", action: "replace", replaces_code: "IN_PREPARATION" }] }, "x");
await add("new", { state_catalog_version: 2 });
const offered = [next(await open("first")), next(await open("new"))];
const rejected = [await move("first", "CREATED", "CUSTOM_1"), await move("new", "CREATED", "IN_PREPARATION"),
  await move("first", "CREATED", "READY"), await move("first", "CREATED", "NOTHING")].map(code);
const accepted = [await move("first", "CREATED", "IN_PREPARATION"), await move("new", "CREATED", "CUSTOM_1")];
emit([offered, rejected, accepted.map(({ body }) => body.status.label), await steps("first"), await steps("new")]);""")
    offered, rejected, labels, old, new = out
    assert offered == [
        ["IN_PREPARATION", "CANCELLED", "FAILED"], ["CUSTOM_1", "CANCELLED", "FAILED"],
    ]
    assert rejected == [[422, "INVALID_STATE_TRANSITION"]] * 4
    assert labels == ["En preparación", "En el horno"]
    assert (old, new) == (["IN_PREPARATION"], ["CUSTOM_1"])


async def test_an_order_that_changed_is_not_touched(panel) -> None:
    out = panel("""
await add("a", { canonical_status: "READY" });
const before = (await open("a")).body;
const answers = [await move("a", "IN_PREPARATION", "CANCELLED"), await move("a", "CREATED", "READY"),
  await move("a", "IN_PREPARATION", "READY")].map(code);
const after = (await open("a")).body;
emit([answers, JSON.stringify(before) === JSON.stringify(after), await steps("a"), await events("a")]);""")
    assert out == [[[409, "ORDER_CHANGED"]] * 3, True, [], []]


async def test_the_same_request_is_applied_once(panel) -> None:
    out = panel("""
await add("a"); await add("b");
const key = randomUUID();
const together = await Promise.all(Array.from({ length: 6 }, () => move("a", "CREATED", "IN_PREPARATION", { key })));
await move("a", "IN_PREPARATION", "READY");
// It arrives late, when the order already went on: it answers how the order is now.
const late = await move("a", "CREATED", "IN_PREPARATION", { key: key.toUpperCase() });
const other = await move("b", "CREATED", "IN_PREPARATION", { key });
emit([together.map(({ status, body }) => [status, body.status?.code]), [late.status, late.body.status.code], other.status,
  await steps("a"), (await events("a")).length]);""")
    together, late, other, steps, events = out
    assert together == [[200, "IN_PREPARATION"]] * 6
    assert late == [200, "READY"]
    assert other == 200
    assert steps == ["IN_PREPARATION", "READY"] and events == 2


async def test_two_people_at_once_have_one_result(panel) -> None:
    out = panel("""
const as = await login(await person("write"));
const out = [];
for (let n = 0; n < 8; n++) {
  await add(`o${n}`);
  const answers = await Promise.all([move(`o${n}`, "CREATED", "IN_PREPARATION"),
    move(`o${n}`, "CREATED", n % 2 ? "CANCELLED" : "IN_PREPARATION", { as })]);
  out.push([answers.map(code).sort(), (await steps(`o${n}`)).length, (await events(`o${n}`)).length]);
}
emit(out);""")
    assert out == [[[[200, None], [409, "ORDER_CHANGED"]], 1, 1]] * 8


async def test_who_cannot_change_it(panel) -> None:
    out = panel("""
await add("a");
await add("saving", { channel: null });
const reader = await login(await person("read"));
const demoted = await person("write");
const as = await login(demoted);
const first = (await open("a", as)).body.next_states.length;
await pool.query("UPDATE panel_user SET role = 'read' WHERE id = $1", [demoted]);
emit([first, next(await open("a", reader)), [await move("a", "CREATED", "CANCELLED", { as: reader }),
  await move("a", "CREATED", "CANCELLED", { as }), await move("saving", "CREATED", "CANCELLED"),
  await move("nothing", "CREATED", "CANCELLED"), await move("a'b", "CREATED", "CANCELLED")].map(code),
  await steps("a"), await steps("saving")]);""")
    first, reader, answers, steps, saving = out
    assert first == 3 and reader == [] and steps == saving == []
    assert answers == [[403, "FORBIDDEN"]] * 2 + [[404, "ORDER_NOT_FOUND"]] * 3


async def test_wrong_bodies(panel) -> None:
    out = panel("""
await add("a");
const good = { from_status: "CREATED", to_status: "CANCELLED", idempotency_key: randomUUID() };
const wrong = [undefined, {}, { ...good, reason: "x" }, { ...good, idempotency_key: "1" }, { ...good, idempotency_key: null },
  { ...good, to_status: "CREATED" }, { ...good, to_status: ["CANCELLED"] }, { ...good, from_status: "" },
  { ...good, from_status: null }, { ...good, to_status: "A".repeat(65) }];
emit([(await Promise.all(wrong.map((body) => send("a", body)))).map(code), await steps("a")]);""")
    assert out == [[[422, "INVALID_REQUEST"]] * 10, []]
