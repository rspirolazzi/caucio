"""What the channel is told about an order that moves, and what it tells, with PostgreSQL."""

from __future__ import annotations

import pytest

from tests.channel_helpers import CONFIRMED, NOT_TOLD, UNAVAILABLE, refused
from tests.integration.test_channel_actions import tenant  # noqa: F401

pytestmark = pytest.mark.integration

# Orders that were accepted. `go` is a person that moves them.
STEPS = """
const FLOW = ["IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED"];
const at = (canonical_status) => ({ canonical_status, respond_by: null });
const go = async (id, ...path) => {
  const answers = [];
  for (const to of path) answers.push((await move(id, await status(id), to)).status);
  return answers;
};
const kinds = async (id) => (await events(id)).map(([type]) => type).filter((type) => type !== "order.status_changed");
// The sender that wakes up with the change can be the one that has it.
const settle = async () => {
  for (let n = 0; n < 100; n++) {
    await run();
    const { rows } = await pool.query("SELECT 1 FROM channel_action WHERE status = 'sending' OR (status = 'pending' AND next_attempt_at <= now())");
    if (!rows.length) return;
    await new Promise((done) => setTimeout(done, 20));
  }
};
"""


async def test_each_channel_is_told_what_it_knows(tenant) -> None:  # noqa: F811
    out = tenant(STEPS + """
await rappi("r", at("IN_PREPARATION")); await peya("m", "merchant", at("IN_PREPARATION"));
await peya("c", "channel", at("IN_PREPARATION")); await add("t", at("IN_PREPARATION"));
const answers = [];
for (const id of ["r", "m", "c", "t"]) { answers.push(await go(id, "READY", "IN_TRANSIT", "DELIVERED")); await settle(); }
emit([answers, await states("r"), await states("m"), await states("c"), await states("t"), (await actions("r"))[0].requested_by === admin]);""")
    answers, rappi, merchant, courier, test, own = out
    assert answers == [[200, 200, 200]] * 4 and own is True
    assert rappi == courier == [["ready", "confirmed", 1, None]]
    assert merchant == [["dispatched", "confirmed", 1, None]] and test == []
    assert [(body["path"].split("/")[-2], body["kind"]) for body in tenant.gateway.received] == [
        ("R-r", "ready"), ("R-m", "dispatched"), ("R-c", "ready"),
    ]


async def test_when_only_the_channel_knows_who_delivers(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [CONFIRMED, NOT_TOLD]
    out = tenant(STEPS + """
await peya("a", "customer", at("IN_PREPARATION"));
await go("a", "READY"); await settle(); await go("a", "IN_TRANSIT"); await settle();
emit((await actions("a")).map((a) => [a.kind, a.status, a.notified]));""")
    assert out == [["ready", "confirmed", True], ["dispatched", "confirmed", False]]


async def test_the_states_of_the_merchant(tenant) -> None:  # noqa: F811
    out = tenant(STEPS + """
const { createCatalogVersion } = await load("services/order-state-catalog.ts");
await createCatalogVersion(pool, { client_request_id: "c", base_version: 1, states: [
  { code: "CUSTOM_1", label: "En el horno", action: "add", after: "IN_PREPARATION" },
  { code: "CUSTOM_2", label: "En el mostrador", action: "replace", replaces_code: "READY" },
  { code: "CUSTOM_3", label: "Con el cadete", action: "add", after: "CUSTOM_2" }] }, "x");
await rappi("a", { ...at("IN_PREPARATION"), state_catalog_version: 2 });
const flow = (await pool.query("SELECT code FROM order_state_definition WHERE catalog_version = 2 ORDER BY sort_order")).rows.map((r) => r.code);
const seen = [];
for (const to of flow.slice(flow.indexOf("IN_PREPARATION") + 1).filter((code) => !["CANCELLED", "FAILED"].includes(code))) {
  const [answer] = await go("a", to); await settle();
  seen.push([to, answer, (await actions("a")).map((a) => a.kind)]);
}
emit(seen);""")
    kinds = {state: (answer, told) for state, answer, told in out}
    assert kinds["CUSTOM_1"] == (200, []) and kinds["CUSTOM_2"] == (200, ["ready"])
    assert kinds["CUSTOM_3"] == kinds["DELIVERED"] == (200, ["ready"])
    assert len(tenant.gateway.received) == 1


async def test_what_the_channel_says_is_not_sent_back(tenant) -> None:  # noqa: F811
    out = tenant(STEPS + """
await rappi("a", at("IN_PREPARATION"));
await report("a", "READY"); await report("a", "IN_TRANSIT"); await report("a", "DELIVERED"); await settle();
emit([await status("a"), await states("a")]);""")
    assert out == ["DELIVERED", []] and not tenant.gateway.received


async def test_a_failure_does_not_stop_the_order(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [UNAVAILABLE]
    out = tenant(STEPS + """
await rappi("a", at("IN_PREPARATION"));
const answer = await go("a", "READY"); await settle();
const waits = [];
for (let n = 0; n < 5; n++) {
  if (n) { await now(); await settle(); }
  waits.push(Object.values((await pool.query("SELECT round(extract(epoch FROM next_attempt_at - now()))::int AS s, status, error_code FROM channel_action")).rows[0]));
}
const moved = await go("a", "IN_TRANSIT");
const before = await kinds("a");
await pool.query("UPDATE channel_action SET expires_at = now() + interval '1 minute'"); await now(); await settle();
const failed = [await status("a"), await states("a"), await kinds("a"), (await open("a")).body.channel_action.can_retry];
emit([answer, waits, moved, before, failed]);""")
    answer, waits, moved, before, failed = out
    assert answer == moved == [200] and before == []
    # The query comes a moment after the wait was saved.
    assert [[s - 5 < left <= s, *rest] for s, (left, *rest) in zip(
        (10, 30, 60, 300, 900), waits, strict=True
    )] == [[True, "pending", "CHANNEL_UNAVAILABLE"]] * 5
    assert failed == [
        "IN_TRANSIT", [["ready", "failed", 6, "CHANNEL_UNAVAILABLE"]], ["channel.action_failed"], True,
    ]


async def test_a_notice_that_failed_is_tried_by_hand(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [UNAVAILABLE, CONFIRMED]
    out = tenant(STEPS + """
await rappi("a", at("IN_PREPARATION")); await go("a", "READY"); await settle();
await pool.query("UPDATE channel_action SET status = 'failed', next_attempt_at = NULL");
const [action] = await actions("a");
const retry = () => call(retryRoute, { method: "POST", headers: bearer(token), params: { order_id: "a", action_id: action.id } });
const answer = await retry(); await settle();
const done = await states("a");
await pool.query("UPDATE channel_action SET status = 'failed'"); await go("a", "FAILED");
const closed = await retry();
emit([answer.status, done, await status("a"), closed.status, closed.body.code]);""")
    assert out == [202, [["ready", "confirmed", 2, None]], "FAILED", 409, "ORDER_CHANGED"]


async def test_the_channel_or_a_person_moves_it_first(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [UNAVAILABLE]
    out = tenant(STEPS + """
const out = {};
for (const id of ["further", "before", "cancelled", "failed"]) {
  await rappi(id, at("IN_PREPARATION")); await go(id, "READY"); await settle();
}
await report("further", "IN_TRANSIT"); await report("before", "IN_PREPARATION");
await report("cancelled", "CANCELLED"); await go("failed", "FAILED");
for (const id of ["further", "before", "cancelled", "failed"]) out[id] = [await status(id), (await states(id))[0].slice(0, 2)];
emit(out);""")
    assert out == {
        "further": ["IN_TRANSIT", ["ready", "confirmed"]],
        "before": ["READY", ["ready", "pending"]],
        "cancelled": ["CANCELLED", ["ready", "obsolete"]],
        "failed": ["FAILED", ["ready", "obsolete"]],
    }


async def test_the_channel_had_cancelled_it(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [refused("CANCELLED")]
    out = tenant(STEPS + """
await rappi("a", at("IN_PREPARATION")); await go("a", "READY"); await settle();
emit([await status("a"), await states("a"), (await authors("a")).at(-1)]);""")
    assert out == [
        "CANCELLED", [["ready", "refused", 1, "CHANNEL_ORDER_CHANGED"]],
        ["CANCELLED", "system", False, "rappi"],
    ]


async def test_cancelling_while_the_channel_admits_it(tenant) -> None:  # noqa: F811
    out = tenant(STEPS + """
const cancel = (id) => want(id, "cancel", { reason: "CLOSED" }).then(() => "saved", (error) => error.code);
const offered = async (id) => (await open(id)).body.channel_options.cancel?.reasons.length ?? null;
const out = [];
for (const [id, make] of [["r", () => rappi("r", at("IN_PREPARATION"))], ["c", () => peya("c", "channel", at("IN_PREPARATION"))],
    ["c2", () => peya("c2", "channel", at("READY"))], ["m", () => peya("m", "merchant", at("READY"))],
    ["m2", () => peya("m2", "merchant", at("IN_TRANSIT"))]]) {
  await make();
  const before = [await offered(id), await cancel(id)];
  await settle();
  out.push([id, ...before, await status(id)]);
}
emit([out, await authors("c"), (await actions("c"))[0].reason]);""")
    rows, authors, reason = out
    assert rows == [
        ["r", None, "CHANNEL_ACTION_NOT_ALLOWED", "IN_PREPARATION"],
        ["c", 6, "saved", "CANCELLED"],
        ["c2", None, "CHANNEL_ACTION_NOT_ALLOWED", "READY"],
        ["m", 6, "saved", "CANCELLED"],
        ["m2", None, "CHANNEL_ACTION_NOT_ALLOWED", "IN_TRANSIT"],
    ]
    assert authors == [["CANCELLED", "user", True, "panel"]] and reason == "CLOSED"


async def test_a_cancellation_that_the_channel_refuses(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [refused(code="CHANNEL_REFUSED"), UNAVAILABLE]
    out = tenant(STEPS + """
await peya("a", "merchant", at("IN_PREPARATION")); await want("a", "cancel", { reason: "CLOSED" }); await settle();
const refusal = [await status("a"), await states("a"), (await open("a")).body.next_states.map((s) => s.code)];
// One that failed, when the order is already too far.
await peya("b", "merchant", at("IN_PREPARATION")); await want("b", "cancel", { reason: "CLOSED" }); await run();
await pool.query("UPDATE channel_action SET status = 'failed' WHERE order_id = 'b'");
const can = async () => (await open("b")).body.channel_action.can_retry;
const before = await can(); await pool.query(`UPDATE "order" SET canonical_status = 'IN_TRANSIT' WHERE id = 'b'`);
emit([refusal, before, await can()]);""")
    refusal, before, after = out
    assert refusal == [
        "IN_PREPARATION", [["cancel", "refused", 1, "CHANNEL_REFUSED"]], ["READY", "FAILED"],
    ]
    assert (before, after) == (True, False)


async def test_a_cancellation_closes_the_notice_on_its_way(tenant) -> None:  # noqa: F811
    tenant.gateway.replies = [UNAVAILABLE, CONFIRMED]
    out = tenant(STEPS + """
await peya("a", "customer", at("IN_PREPARATION"));
await pool.query(`INSERT INTO channel_action (order_id, kind, requested_by, requested_by_type, idempotency_key, next_attempt_at, expires_at)
  VALUES ('a', 'ready', 'x', 'user', 'notice:ready', now(), now() + interval '20 minutes')`);
await run(); await want("a", "cancel", { reason: "CLOSED" }); await settle();
emit([await status("a"), (await states("a")).map((s) => s.slice(0, 2))]);""")
    assert out == ["CANCELLED", [["ready", "obsolete"], ["cancel", "confirmed"]]]


async def test_an_order_without_connection(tenant) -> None:  # noqa: F811
    out = tenant(STEPS + """
await rappi("a", at("IN_PREPARATION"));
await pool.query(`INSERT INTO channel_action (order_id, kind, status, requested_by, requested_by_type, idempotency_key, error_code)
  VALUES ('a', 'accept', 'failed', 'x', 'user', 'x', 'CHANNEL_NOT_CONNECTED')`);
await go("a", "READY"); await settle();
emit([await status("a"), (await actions("a")).length]);""")
    assert out == ["READY", 1]


async def test_the_orders_that_a_disconnection_would_leave(tenant) -> None:  # noqa: F811
    out = tenant(STEPS + """
const { GET: openRoute } = await load("api/internal/orders/open/route.ts");
await rappi("new"); await rappi("cooking", at("IN_PREPARATION")); await rappi("late", { respond_by: minutes(-1) });
for (const state of ["DELIVERED", "CANCELLED", "FAILED"]) await rappi(state, at(state));
await add("test", at("IN_PREPARATION")); await peya("other");
const count = async (channel, token = "internal") => {
  const { status, body } = await call(openRoute, { headers: { "x-internal-token": token }, query: channel ? { channel } : {} });
  return [status, body?.open ?? null];
};
emit([await count("rappi"), await count("pedidosya"), await count("glovo"), await count(), await count("rappi", "x")]);""")
    assert out == [[200, 3], [200, 1], [200, 0], [422, None], [401, None]]
