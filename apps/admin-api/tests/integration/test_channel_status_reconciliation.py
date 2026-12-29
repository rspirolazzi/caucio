"""What an event of the sales channel does to the state of an order."""

from __future__ import annotations

from itertools import pairwise

import pytest

from tests.node_helpers import run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

REPORT = """
const pool = database(process.env.DATABASE_URL);
const { upsertIngestedOrder } = await load("services/order-ingestion.ts");
const { transitionOrder } = await load("services/order-state-transitions.ts");
const { createCatalogVersion } = await load("services/order-state-catalog.ts");
let events = 0;
const orders = {
  createOrders: async ({ metadata }) => {
    const id = metadata.external_order_id;
    await pool.query(`INSERT INTO "order" (id) VALUES ($1)`, [id]);
    return { id };
  },
  updateOrders: async () => {},
  deleteOrders: (id) => pool.query(`DELETE FROM "order" WHERE id = $1`, [id]),
};
const report = async (id, status, more = {}) => {
  try {
    return await upsertIngestedOrder(orders, pool, {
      channel: "rappi", external_order_id: id, event_id: `e${++events}`, status, raw_status: status ?? "raro",
      mapping_missing: status === null, ...more });
  } catch (error) { return error.code ?? String(error); }
};
const move = (id, ...steps) => steps.reduce((before, to) => before.then(() =>
  transitionOrder(pool, id, to, { actor: { type: "system", id: "system" } })), Promise.resolve());
const order = async (id) => {
  const { rows: [row] } = await pool.query(`SELECT canonical_status AS status, channel_status AS channel,
    channel_moved_after_close AS moved, raw_status AS raw FROM "order" WHERE id = $1`, [id]);
  if (!row) return null;
  const count = async (sql) => (await pool.query(sql, [id])).rows[0].n;
  row.history = await count("SELECT count(*)::int AS n FROM order_status_history WHERE order_id = $1");
  row.events = await count("SELECT count(*)::int AS n FROM notification_event WHERE order_id = $1");
  return row;
};
"""


async def reconcile(postgres_container, body: str):
    async with tenant_database(postgres_container) as (_connection, url):
        return run_medusa(REPORT + body, {"DATABASE_URL": url, "NOTIFICATIONS_GATEWAY_URL": ""})


async def test_the_examples_of_the_contract(postgres_container) -> None:
    out = await reconcile(postgres_container, """
const cases = [
  ["behind", ["IN_PREPARATION", "READY"], "IN_PREPARATION"], ["skips", ["IN_PREPARATION"], "IN_TRANSIT"],
  ["delivered", ["IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED"], "CANCELLED"],
  ["cancelled", ["CANCELLED"], "READY"], ["same", ["IN_PREPARATION"], "IN_PREPARATION"],
  ["closes", ["IN_PREPARATION"], "FAILED"], ["failed", ["FAILED"], "CANCELLED"],
];
const out = {};
for (const [id, steps, status] of cases) {
  await report(id, "CREATED");
  await move(id, ...steps);
  const before = await order(id);
  const { status_applied } = await report(id, status);
  const after = await order(id);
  out[id] = [after.status, after.channel, status_applied, after.history - before.history, after.events - before.events, after.raw];
}
out.first = [(await report("first", "READY")).status_applied, await order("first")];
emit(out);""")
    assert out == {
        "behind": ["READY", "IN_PREPARATION", False, 0, 0, "IN_PREPARATION"],
        "skips": ["IN_TRANSIT", "IN_TRANSIT", True, 1, 1, "IN_TRANSIT"],
        "delivered": ["DELIVERED", "CANCELLED", False, 0, 0, "CANCELLED"],
        "cancelled": ["CANCELLED", "READY", False, 0, 0, "READY"],
        "same": ["IN_PREPARATION", "IN_PREPARATION", True, 0, 0, "IN_PREPARATION"],
        "closes": ["FAILED", "FAILED", True, 1, 1, "FAILED"],
        "failed": ["FAILED", "CANCELLED", False, 0, 0, "CANCELLED"],
        "first": [True, {"status": "READY", "channel": "READY", "moved": False, "raw": "READY",
                         "history": 2, "events": 2}],
    }


async def test_the_states_of_the_merchant(postgres_container) -> None:
    out = await reconcile(postgres_container, """
await report("early", "CREATED");
await createCatalogVersion(pool, { client_request_id: "c", base_version: 1, states: [
  { code: "CUSTOM_1", label: "En el horno", action: "replace", replaces_code: "IN_PREPARATION" },
  { code: "CUSTOM_2", label: "Control", action: "add", after: "READY" },
  { code: "CUSTOM_3", label: "Retirado", action: "replace", replaces_code: "DELIVERED" },
] }, "x");
const short = ({ status, channel }) => [status, channel];
const out = {};
await report("a", "IN_PREPARATION"); out.replaced = short(await order("a"));
await report("a", "READY"); await move("a", "CUSTOM_2"); await report("a", "READY"); out.added = short(await order("a"));
await report("a", "DELIVERED"); out.closed = short(await order("a"));
await report("a", "IN_TRANSIT"); out.stays = short(await order("a"));
await report("early", "IN_PREPARATION"); out.pinned = short(await order("early"));
// Neither creates an order nor changes one.
out.unknown = [await report("b", "PACKED"), await order("b"), await report("a", "PACKED"), short(await order("a"))];
emit(out);""")
    assert out == {
        "replaced": ["CUSTOM_1", "CUSTOM_1"], "added": ["CUSTOM_2", "READY"],
        "closed": ["CUSTOM_3", "CUSTOM_3"], "stays": ["CUSTOM_3", "IN_TRANSIT"],
        "pinned": ["IN_PREPARATION", "IN_PREPARATION"],
        "unknown": ["INVALID_STATE_TRANSITION", None, "INVALID_STATE_TRANSITION",
                    ["CUSTOM_3", "IN_TRANSIT"]],
    }


async def test_repeated_and_unknown_events(postgres_container) -> None:
    out = await reconcile(postgres_container, """
const same = { event_id: "again" };
await report("a", "IN_PREPARATION", same);
const first = await order("a");
await Promise.all([1, 2, 3].map(() => report("a", "IN_PREPARATION", same)));
const again = await order("a");
const unknown = await report("a", null);
emit([first, again, unknown.status_applied, unknown.mapping_alert_id !== null, await order("a")]);""")
    first, again, applied, alert, after = out
    assert first == again and first["history"] == 2
    assert (applied, alert) == (False, True)
    assert (after["status"], after["channel"], after["raw"]) == ("IN_PREPARATION", None, "raro")


async def test_at_the_same_time_as_a_person(postgres_container) -> None:
    out = await reconcile(postgres_container, """
const out = [];
for (let n = 0; n < 8; n++) {
  const id = `o${n}`;
  await report(id, "CREATED");
  await Promise.allSettled([move(id, "IN_PREPARATION"), report(id, "READY"), report(id, "IN_PREPARATION")]);
  const { rows } = await pool.query("SELECT from_status, to_status FROM order_status_history WHERE order_id = $1 ORDER BY occurred_at", [id]);
  out.push([(await order(id)).status, rows.map((row) => [row.from_status, row.to_status])]);
}
emit(out);""")
    for status, history in out:
        assert status == "READY"
        # Each change starts where the one before ended.
        assert history[0] == [None, "CREATED"] and history[-1][1] == "READY"
        assert all(after[0] == before[1] for before, after in pairwise(history))


async def test_the_channel_that_goes_on_after_the_order_was_closed(postgres_container) -> None:
    out = await reconcile(postgres_container, """
const out = [];
const moved = async () => out.push((await order("a")).moved);
await report("a", "IN_PREPARATION"); await move("a", "CANCELLED"); await moved();
await report("a", "IN_PREPARATION"); await moved();
await report("a", "READY"); await moved();
await report("a", "READY"); await moved();
await report("a", null); await moved();
await report("a", "CANCELLED"); await moved();
emit(out);""")
    assert out == [False, False, True, True, True, False]
