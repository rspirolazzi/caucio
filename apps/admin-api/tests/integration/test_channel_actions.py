"""From what a person decides to what the channel answers, with PostgreSQL."""

from __future__ import annotations

import json

import pytest

from tests.channel_helpers import (
    CONFIRMED,
    NOT_TOLD,
    UNAVAILABLE,
    ChannelGateway,
    refused,
    run_channel,
)
from tests.contract.test_user_panel_orders import ITEMS
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

PERSON = ["user", True, "panel"]
CHANNEL = ["system", False, "rappi"]


@pytest.fixture
async def tenant(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)

        class Tenant:
            gateway = ChannelGateway()
            db = connection

            def __call__(self, body: str):
                return run_channel(url, self.gateway, body)

        yield Tenant()


async def test_the_state_changes_when_the_channel_answers(tenant) -> None:
    before, *after = tenant("""
await rappi("a"); await rappi("b");
await want("a", "accept", { minutes: 15 }); await reject("b");
const before = [await status("a"), await status("b"), await states("a")];
await run();
emit([before, [await status("a"), await states("a"), await authors("a")],
  [await status("b"), await states("b"), await authors("b")], await events("b"),
  (await actions("a")).map((a) => [a.notified, a.finished_at !== null, a.locked_until])]);""")
    assert before == ["CREATED", "CREATED", [["accept", "pending", 0, None]]]
    accepted, rejected, events, action = after
    assert accepted == [
        "IN_PREPARATION", [["accept", "confirmed", 1, None]], [["IN_PREPARATION", *PERSON]],
    ]
    assert rejected == ["CANCELLED", [["reject", "confirmed", 1, None]], [["CANCELLED", *PERSON]]]
    assert events == [["order.cancelled", "CANCELLED"]] and action == [[True, True, None]]
    first, second = tenant.gateway.received
    assert first.pop("action_id") and second.pop("action_id")
    assert first.pop("requested_at") and second.pop("requested_at")
    base = {"attempt": 1, "delivery_by": "channel", "token": "t"}
    path = "/internal/channels/rappi/orders/R-{}/actions"
    assert first == {**base, "kind": "accept", "minutes": 15, "path": path.format("a")}
    # A reason that Rappi does not have is not sent.
    assert second == {**base, "kind": "reject", "path": path.format("b")}


async def test_what_pedidosya_needs(tenant) -> None:
    tenant.gateway.replies = [CONFIRMED, NOT_TOLD, CONFIRMED]
    out = tenant("""
await peya("a"); await peya("b", "channel"); await peya("c", undefined, { fulfilment: null });
await item("a", "1", { position: 1, channel_item: { _id: "x" } }); await item("a", "2", { position: 0, channel_item: { _id: "y" } });
await item("a", "3");
await want("a", "accept", { minutes: 25 }); await run();
await want("b", "accept", { minutes: null }); await run();
await want("c", "reject", { reason: "CLOSED" }); await run();
emit(await Promise.all(["a", "b", "c"].map(async (id) => [await status(id), (await actions(id))[0].notified])));""")
    assert out == [["IN_PREPARATION", True], ["IN_PREPARATION", False], ["CANCELLED", True]]
    sent = tenant.gateway.received
    assert sent[0]["items"] == [{"_id": "y"}, {"_id": "x"}]
    # Without knowing who delivers it, the gateway asks the channel.
    assert [body["delivery_by"] for body in sent] == ["merchant", "channel", "customer"]
    assert (sent[2]["reason"], sent[2]["items"]) == ("CLOSED", [])


async def test_a_state_of_the_merchant_replaces_the_canonical_one(tenant) -> None:
    out = tenant("""
const { createCatalogVersion } = await load("services/order-state-catalog.ts");
await createCatalogVersion(pool, { client_request_id: "c", base_version: 1,
  states: [{ code: "CUSTOM_1", label: "En el horno", action: "replace", replaces_code: "IN_PREPARATION" }] }, "x");
await rappi("a", { state_catalog_version: 2 });
await want("a", "accept"); await run();
emit([await status("a"), await states("a")]);""")
    assert out == ["CUSTOM_1", [["accept", "confirmed", 1, None]]]


async def test_two_people_and_a_repeated_key(tenant) -> None:
    out = tenant("""
const other = await person("write");
await rappi("a");
const answers = await Promise.allSettled([want("a", "accept"), reject("a", other), want("a", "accept"), reject("a", other)]);
await rappi("b");
const key = randomUUID();
await Promise.all([want("b", "accept", { key }), want("b", "accept", { key }), want("b", "accept", { key })]);
await Promise.all([run(), run(), run()]);
await want("b", "accept", { key });
emit([answers.map((a) => a.reason?.code ?? "saved").sort(), (await actions("a")).length, await states("b"), await steps("b")]);""")
    answers, saved, states, steps = out
    assert answers == ["CHANNEL_ACTION_PENDING"] * 3 + ["saved"]
    assert saved == 1 and states == [["accept", "confirmed", 1, None]] and steps == ["IN_PREPARATION"]
    # Several senders at once, and each decision arrived once.
    assert len(tenant.gateway.received) == 2


async def test_when_it_is_tried_again(tenant) -> None:
    tenant.gateway.replies = [UNAVAILABLE]
    out = tenant("""
await rappi("a"); await want("a", "accept");
const waits = [];
for (let n = 0; n < 5; n++) {
  await now(); await run();
  const { rows } = await pool.query("SELECT round(extract(epoch FROM next_attempt_at - now()))::int AS s, status, error_code FROM channel_action");
  waits.push(Object.values(rows[0]));
}
emit([waits, await status("a"), await events("a")]);""")
    waits, status, events = out
    assert waits == [[seconds, "pending", "CHANNEL_UNAVAILABLE"] for seconds in (1, 2, 5, 10, 10)]
    assert status == "CREATED" and events == []
    # From the second one, the gateway asks the channel before repeating.
    assert [body["attempt"] for body in tenant.gateway.received] == [1, 2, 3, 4, 5]


async def test_the_channel_says_how_long_to_wait(tenant) -> None:
    tenant.gateway.replies = [
        (503, {"code": "CHANNEL_RATE_LIMITED", "message": "x"}, {"Retry-After": "17"}),
    ]
    out = tenant("""
await rappi("a"); await want("a", "accept"); await run();
emit((await pool.query("SELECT round(extract(epoch FROM next_attempt_at - now()))::int AS s, error_code FROM channel_action")).rows);""")
    assert out == [{"s": 17, "error_code": "CHANNEL_RATE_LIMITED"}]


async def test_a_failure_that_ends(tenant) -> None:
    tenant.gateway.replies = [UNAVAILABLE, UNAVAILABLE, CONFIRMED]
    out = tenant("""
await peya("a"); await want("a", "accept", { minutes: 25 }); await run();
// The two minutes have passed.
await pool.query("UPDATE channel_action SET expires_at = now(), next_attempt_at = now()"); await run();
const failed = [await states("a"), await status("a"), await events("a")];
const notices = (await pool.query("SELECT e.type, e.payload, d.read_at, d.recipient_id = $1 AS own FROM notification_event e JOIN notification_delivery d ON d.event_id = e.id", [admin])).rows;
await retryAction(pool, "a", (await actions("a"))[0].id);
const again = (await pool.query("SELECT status, expires_at > now() + interval '110 seconds' AS time FROM channel_action")).rows[0];
await run();
emit([failed, notices, again, await states("a"), await status("a")]);""")
    failed, notices, again, states, status = out
    assert failed == [
        [["accept", "failed", 2, "CHANNEL_UNAVAILABLE"]], "CREATED",
        [["channel.action_failed", None]],
    ]
    assert notices == [{
        "type": "channel.action_failed", "read_at": None, "own": True,
        "payload": {"sales_channel": "pedidosya", "reason": "CHANNEL_UNAVAILABLE"},
    }]
    assert again == {"status": "pending", "time": True}
    assert states == [["accept", "confirmed", 3, None]] and status == "IN_PREPARATION"


async def test_the_process_stopped_in_the_middle(tenant) -> None:
    out = tenant("""
await rappi("a"); await want("a", "accept");
await pool.query("UPDATE channel_action SET status = 'sending', attempts = 1, locked_until = now() + interval '1 minute'");
await run();
const waiting = await states("a");
await pool.query("UPDATE channel_action SET locked_until = now()");
await run();
emit([waiting, await states("a"), await steps("a")]);""")
    waiting, states, steps = out
    assert waiting == [["accept", "sending", 1, None]]
    assert states == [["accept", "confirmed", 2, None]] and steps == ["IN_PREPARATION"]
    assert [body["attempt"] for body in tenant.gateway.received] == [2]


async def test_an_answer_that_arrives_after_its_lease(tenant) -> None:
    """The one that took its place already asked the channel."""
    tenant.gateway.replies, tenant.gateway.delay = [refused(), CONFIRMED], 0.6
    out = tenant("""
await rappi("a"); await want("a", "accept");
const slow = run();
await new Promise((done) => setTimeout(done, 200));
await pool.query("UPDATE channel_action SET locked_until = now()");
await Promise.all([slow, run()]);
emit([await states("a"), await status("a")]);""")
    assert out == [[["accept", "confirmed", 2, None]], "IN_PREPARATION"]


async def test_the_notice_of_the_channel_arrives_first(tenant) -> None:
    tenant.gateway.delay = 0.5
    out = tenant("""
for (const id of ["taken", "cancelled", "rejected", "lost"]) await rappi(id);
await want("taken", "accept");
const sending = run();
await new Promise((done) => setTimeout(done, 200));
await report("taken", "IN_PREPARATION");
await sending;
// These were waiting to be tried again.
await want("cancelled", "accept"); await reject("rejected"); await reject("lost");
await pool.query("UPDATE channel_action SET next_attempt_at = now() + interval '1 hour' WHERE status = 'pending'");
await report("cancelled", "CANCELLED"); await report("rejected", "CANCELLED"); await report("lost", "IN_PREPARATION");
const out = {};
for (const id of ["taken", "cancelled", "rejected", "lost"]) out[id] = [await status(id), (await states(id))[0], await authors(id)];
emit(out);""")
    assert out == {
        # Once, although both said it.
        "taken": ["IN_PREPARATION", ["accept", "confirmed", 1, None], [["IN_PREPARATION", *CHANNEL]]],
        "cancelled": ["CANCELLED", ["accept", "obsolete", 0, "CHANNEL_ORDER_CHANGED"], [["CANCELLED", *CHANNEL]]],
        "rejected": ["CANCELLED", ["reject", "confirmed", 0, None], [["CANCELLED", *CHANNEL]]],
        "lost": ["IN_PREPARATION", ["reject", "obsolete", 0, "CHANNEL_ORDER_CHANGED"], [["IN_PREPARATION", *CHANNEL]]],
    }
    assert len(tenant.gateway.received) == 1


async def test_the_channel_refuses(tenant) -> None:
    tenant.gateway.replies = [refused("CANCELLED"), refused(code="CHANNEL_REFUSED")]
    out = tenant("""
await rappi("a"); await want("a", "accept"); await run();
await rappi("b"); await want("b", "accept"); await run();
emit([await status("a"), await states("a"), await authors("a"), (await events("a")).map((e) => e[0]).sort(),
  await status("b"), await states("b"), (await events("b")).map((e) => e[0])]);""")
    assert out == [
        "CANCELLED", [["accept", "refused", 1, "CHANNEL_ORDER_CHANGED"]], [["CANCELLED", *CHANNEL]],
        ["channel.action_failed", "order.cancelled"],
        "CREATED", [["accept", "refused", 1, "CHANNEL_REFUSED"]], ["channel.action_failed"],
    ]


async def test_a_channel_that_is_not_connected_any_more(tenant) -> None:
    tenant.gateway.replies = [(409, {"code": "CHANNEL_NOT_CONNECTED", "message": "x"}), CONFIRMED]
    out = tenant("""
await rappi("a"); await rappi("b");
const before = next(await open("a"));
await want("a", "accept"); await run();
const after = (await open("a")).body;
const moved = await move("a", "CREATED", "IN_PREPARATION");
// It was connected again, and the person prefers to tell it.
await pool.query(`INSERT INTO channel_action (order_id, kind, status, requested_by, requested_by_type, idempotency_key, error_code, attempts)
  VALUES ('b', 'accept', 'failed', $1, 'user', 'x', 'CHANNEL_NOT_CONNECTED', 1)`, [admin]);
await retryAction(pool, "b", (await actions("b"))[0].id); await run();
emit([before, after.next_states.map((s) => s.code), after.channel_options, after.channel_action.error_code, moved.status,
  await steps("a"), await status("b")]);""")
    before, after, options, error, moved, steps, retried = out
    assert before == [] and after == ["IN_PREPARATION", "CANCELLED", "FAILED"]
    assert (options, error, moved) == (None, "CHANNEL_NOT_CONNECTED", 200)
    assert steps == ["IN_PREPARATION"] and retried == "IN_PREPARATION"


async def test_a_notice_when_a_third_of_the_time_is_left(tenant) -> None:
    out = tenant("""
await person("write"); await person("read");
await rappi("soon", { created_at: minutes(-3), respond_by: minutes(1) });
await rappi("later", { created_at: minutes(-2), respond_by: minutes(2) });
await rappi("answered", { created_at: minutes(-3), respond_by: minutes(1), canonical_status: "READY" });
await rappi("sending", { created_at: minutes(-3), respond_by: minutes(1) });
await want("sending", "accept"); await pool.query("UPDATE channel_action SET next_attempt_at = now() + interval '1 hour'");
await peya("without"); await add("test", { created_at: minutes(-3), respond_by: minutes(1) });
await run(); await run();
emit((await pool.query("SELECT e.order_id, e.type, e.processed_at IS NOT NULL AS closed, d.channel, d.status FROM notification_event e JOIN notification_delivery d ON d.event_id = e.id")).rows.map(Object.values));""")
    # For the two people that can answer, and nothing for the buyer.
    assert out == [["soon", "order.expiring", True, "in_app", "delivered"]] * 2


@pytest.mark.parametrize(
    ("state", "status", "accepted", "author"),
    [
        ({"raw_status": "NOT_OFFERED", "status": None}, "FAILED", "obsolete", CHANNEL),
        ({"raw_status": "TIMEOUT", "status": "FAILED"}, "FAILED", "obsolete", CHANNEL),
        # The answer was lost, but it had arrived in time.
        ({"raw_status": "taken", "status": "IN_PREPARATION"}, "IN_PREPARATION", "confirmed", PERSON),
        ({"raw_status": "SENT", "status": "CREATED"}, "CREATED", "obsolete", None),
        ({"raw_status": "strange", "status": None}, "CREATED", "obsolete", None),
        (None, "CREATED", "obsolete", None),
    ],
)
async def test_an_order_whose_time_ended(tenant, state, status, accepted, author) -> None:
    tenant.gateway.order = (200, state) if state else UNAVAILABLE
    out = tenant("""
await rappi("quiet", { created_at: minutes(-5), respond_by: minutes(-1) });
await rappi("trying"); await want("trying", "accept");
await pool.query("UPDATE channel_action SET attempts = 2, expires_at = now() - interval '1 minute'");
await pool.query(`UPDATE "order" SET respond_by = now() - interval '1 minute'`);
await rappi("grace", { respond_by: minutes(-0.05) });
await run(); await run();
emit([await status("quiet"), await status("trying"), (await states("trying"))[0].slice(0, 2), await authors("trying"), await status("grace")]);""")
    history = [[status, *author]] if author else []
    assert out == [status, status, ["accept", accepted], history, "CREATED"]
    # Nothing is sent after the time ended, and each order is asked for once.
    assert not tenant.gateway.received and len(tenant.gateway.asked) == 2


async def test_it_works_by_itself(tenant) -> None:
    """Through the routes, with its own timers."""
    tenant.gateway.replies = [UNAVAILABLE, CONFIRMED]
    out = tenant("""
await rappi("a");
const answer = await call(decideRoute, { method: "POST", headers: bearer(token), params: { order_id: "a" },
  body: { kind: "accept", minutes: 20, idempotency_key: randomUUID() } });
const started = Date.now();
while ((await status("a")) === "CREATED" && Date.now() - started < 8000) await new Promise((done) => setTimeout(done, 50));
emit([answer.status, answer.body.status.code, answer.body.channel_action.status, await status("a"), Date.now() - started]);""")
    code, before, action, after, elapsed = out
    assert (code, before, after) == (202, "CREATED", "IN_PREPARATION")
    assert action in ("pending", "sending") and 900 < elapsed < 4000
    assert json.dumps(tenant.gateway.received).count("action_id") == 2
