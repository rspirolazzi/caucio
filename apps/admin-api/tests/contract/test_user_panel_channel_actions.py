"""Contract: specs/008-channel-integrations/contracts/panels.md, Panel Usuario."""

from __future__ import annotations

import pytest

from tests.channel_helpers import UNAVAILABLE, ChannelGateway, run_channel
from tests.contract.test_user_panel_orders import ITEMS
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

RAPPI_REASONS = {
    "OTHER": False, "ITEM_OUT_OF_STOCK": True, "ITEM_NOT_FOUND": True, "ITEM_WRONG_PRICE": True,
    "ORDER_MISSING_ADDRESS_INFORMATION": False, "ORDER_MISSING_INFORMATION": False,
    "ORDER_TOTAL_INCORRECT": False,
}
PEYA_REASONS = dict.fromkeys(
    ("ITEM_UNAVAILABLE", "TOO_BUSY", "CLOSED", "LATE_DELIVERY", "NO_PICKER", "UNABLE_TO_FIND"), False
)

HELPERS = """
const send2 = (order_id, body, as = token) => call(decideRoute, { method: "POST", headers: bearer(as), params: { order_id }, body });
const say = (id, kind, more = {}, as = token) => send2(id, { kind, idempotency_key: randomUUID(), ...more }, as);
const again = (order_id, action_id, as = token) => call(retryRoute, { method: "POST", headers: bearer(as), params: { order_id, action_id } });
const close = (id, state, error_code = null) => pool.query(
  "UPDATE channel_action SET status = $2, error_code = $3, finished_at = now(), attempts = 1 WHERE order_id = $1 AND status IN ('pending', 'sending')", [id, state, error_code]);
"""


@pytest.fixture
async def panel(postgres_container):
    """The gateway never answers, so nothing changes by itself."""
    gateway = ChannelGateway()
    gateway.replies, gateway.delay = [UNAVAILABLE], 30
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        yield lambda body: run_channel(url, gateway, HELPERS + body)


async def test_what_each_order_admits(panel) -> None:
    out = panel("""
const reader = await login(await person("read"));
await rappi("rappi"); await rappi("plain", { fulfilment: null });
await rappi("low", { fulfilment: JSON.stringify({ minutes: { suggested: 90, max: 60 } }) });
await peya("own"); await peya("channel", "channel"); await peya("pickup", "customer", { fulfilment: JSON.stringify({ delivery_by: "customer" }) });
await rappi("late", { respond_by: minutes(-1) });
await add("test");
const out = {};
for (const id of ["rappi", "plain", "low", "own", "channel", "pickup", "late", "test"]) {
  const { body } = await open(id);
  out[id] = [body.can_answer, body.channel_options, next({ body })];
}
const read = (await open("rappi", reader)).body;
emit([out, [read.can_answer, read.channel_options, next({ body: read })],
  (await call(list, asking(reader))).body.items.some((o) => o.can_answer), (await ask()).body.items.filter((o) => o.can_answer).length]);""")
    orders, read, read_list, answerable = out

    def minutes(name: str):
        return orders[name][1]["accept"]["minutes"]

    assert minutes("rappi") == {"suggested": 20, "min": 10, "max": 40}
    assert minutes("low") == {"suggested": 60, "min": 1, "max": 60}
    assert minutes("own") == {"suggested": 25, "min": 1, "max": 240}
    assert minutes("pickup") == {"suggested": 30, "min": 1, "max": 240}
    # Rappi uses the time of the order, and the courier of PedidosYa its own.
    assert minutes("plain") is None and minutes("channel") is None
    for name, reasons in (("rappi", RAPPI_REASONS), ("channel", PEYA_REASONS)):
        assert orders[name][1]["reject"]["reasons"] == [
            {"code": code, "needs_items": needs} for code, needs in reasons.items()
        ]
    for name in ("rappi", "plain", "low", "own", "channel", "pickup"):
        assert orders[name][0] is True and orders[name][1]["cancel"] is None
        assert orders[name][2] == []
    assert orders["late"] == [False, {"accept": None, "reject": None, "cancel": None}, []]
    # The test format is the same as before.
    assert orders["test"] == [False, None, ["IN_PREPARATION", "CANCELLED", "FAILED"]]
    assert read == [False, None, []] and read_list is False and answerable == 6


async def test_when_it_can_be_cancelled(panel) -> None:
    out = panel("""
const out = {};
for (const canonical_status of ["IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED", "CANCELLED"]) {
  const s = canonical_status;
  await rappi(`r${s}`, { canonical_status }); await peya(`m${s}`, "merchant", { canonical_status }); await peya(`c${s}`, "channel", { canonical_status });
  const orders = await Promise.all(["r", "m", "c"].map((k) => open(k + s)));
  out[s] = [orders.map(({ body }) => body.channel_options.cancel !== null), next(orders[0])];
}
emit([out, code(await say("rREADY", "cancel", { reason: "OTHER" })), code(await say("cREADY", "cancel", { reason: "CLOSED" })),
  code(await say("mREADY", "cancel", { reason: "CLOSED" }))]);""")
    cancel, rappi, late, accepted = out
    # Cancelling is never a change of state, but the rest of the flow is.
    assert cancel == {
        "IN_PREPARATION": [[False, True, True], ["READY", "FAILED"]],
        "READY": [[False, True, False], ["IN_TRANSIT", "FAILED"]],
        "IN_TRANSIT": [[False, False, False], ["DELIVERED", "FAILED"]],
        "DELIVERED": [[False] * 3, []], "CANCELLED": [[False] * 3, []],
    }
    assert rappi == late == [409, "CHANNEL_ACTION_NOT_ALLOWED"] and accepted == [202, None]


async def test_only_with_the_channel(panel) -> None:
    out = panel("""
await rappi("a"); await rappi("b", { canonical_status: "IN_PREPARATION" }); await peya("c", "merchant", { canonical_status: "IN_PREPARATION" });
const required = [await move("a", "CREATED", "IN_PREPARATION"), await move("a", "CREATED", "FAILED"), await move("b", "IN_PREPARATION", "CANCELLED")].map(code);
const ready = await move("b", "IN_PREPARATION", "READY");
// Nor from the operator.
const { transitionOrder } = await load("services/order-state-transitions.ts");
const operator = await transitionOrder(pool, "a", "CANCELLED", { actor: { type: "system", id: "x" } }).catch((error) => error.code);
await say("c", "cancel", { reason: "CLOSED" });
const waiting = await open("c");
emit([required, ready.status, operator, code(await move("c", "IN_PREPARATION", "READY")), next(waiting), waiting.body.channel_options]);""")
    required, ready, operator, busy, offered, options = out
    assert required == [[409, "CHANNEL_ACTION_REQUIRED"]] * 3
    assert (ready, operator) == (200, "CHANNEL_ACTION_REQUIRED")
    assert busy == [409, "CHANNEL_ACTION_PENDING"] and offered == []
    assert options == {"accept": None, "reject": None, "cancel": None}


async def test_every_error(panel) -> None:
    out = panel("""
const reader = await login(await person("read"));
await rappi("a"); await rappi("late", { respond_by: minutes(-1) }); await rappi("done", { canonical_status: "READY" });
await peya("fast", "channel"); await add("test"); await add("hidden", { channel: null });
await item("a", "p1"); await item("a", "p2");
const bad = [
  ["accept"], ["accept", { minutes: 9 }], ["accept", { minutes: 41 }], ["accept", { minutes: 20.5 }], ["accept", { minutes: "20" }],
  ["accept", { minutes: 20, reason: "OTHER" }], ["accept", { minutes: 20, item_ids: ["p1"] }], ["accept", { minutes: 20, other: 1 }],
  ["reject"], ["reject", { reason: "TOO_BUSY" }], ["reject", { reason: "OTHER", minutes: 20 }], ["reject", { reason: "x".repeat(65) }],
  ["reject", { reason: "ITEM_OUT_OF_STOCK" }], ["reject", { reason: "ITEM_OUT_OF_STOCK", item_ids: [] }],
  ["reject", { reason: "ITEM_OUT_OF_STOCK", item_ids: ["p1", "other"] }], ["reject", { reason: "ITEM_OUT_OF_STOCK", item_ids: "p1" }],
  ["reject", { reason: "OTHER", item_ids: ["p1"] }], ["ready"], [undefined], ["accept", { minutes: 20, idempotency_key: "x" }]];
const invalid = [];
for (const [kind, more] of bad) invalid.push(code(await say("a", kind, more)));
for (const body of [undefined, [], "x"]) invalid.push(code(await send2("a", body)));
invalid.push(code(await say("fast", "accept", { minutes: 20 })));
const time = { minutes: 20 };
emit([invalid, (await actions("a")).length, Object.fromEntries(Object.entries({
  read: await say("a", "accept", time, reader), late: await say("late", "accept", time), done: await say("done", "reject", { reason: "OTHER" }),
  test: await say("test", "accept", time), hidden: await say("hidden", "accept", time), nobody: await say("nobody", "accept", time),
}).map(([name, answer]) => [name, code(answer)])), (await say("a", "reject", { reason: "ITEM_OUT_OF_STOCK", item_ids: ["p1", "p2", "p1"] })).status,
  (await actions("a"))[0].item_ids, code(await say("a", "accept", time))]);""")
    invalid, saved, errors, accepted, items, pending = out
    assert invalid == [[422, "INVALID_REQUEST"]] * 24 and saved == 0
    assert errors == {
        "read": [403, "FORBIDDEN"], "late": [410, "ORDER_EXPIRED"], "done": [409, "ORDER_CHANGED"],
        "test": [409, "CHANNEL_ACTION_NOT_ALLOWED"], "hidden": [404, "ORDER_NOT_FOUND"],
        "nobody": [404, "ORDER_NOT_FOUND"],
    }
    assert accepted == 202 and items == ["p1", "p2"]
    assert pending == [409, "CHANNEL_ACTION_PENDING"]


async def test_the_result_is_seen_by_everybody(panel) -> None:
    out = panel("""
const other = await login(await person("write"));
await rappi("a");
const sent = (await say("a", "accept", { minutes: 15 })).body;
const seen = (await open("a", other)).body;
await close("a", "refused", "CHANNEL_REFUSED");
await say("a", "reject", { reason: "ORDER_TOTAL_INCORRECT" }, other);
await close("a", "failed", "CHANNEL_UNAVAILABLE");
const reader = await login(await person("read"));
const { body } = await open("a");
emit([sent.channel_action, sent.can_answer, seen.channel_action.author, body.channel_action, body.channel_history, (await ask()).body.items[0].channel_action,
  (await open("a", reader)).body.channel_action.can_retry]);""")
    sent, can_answer, author, last, history, listed, read = out
    assert sent.pop("id") and sent.pop("created_at").endswith("Z")
    assert sent.pop("status") in ("pending", "sending")
    assert sent == {
        "kind": "accept", "notified": False, "minutes": 15, "reason": None, "error_code": None,
        "author": "person-1@x.test", "finished_at": None, "can_retry": False,
    }
    assert can_answer is False and author == "person-1@x.test"
    assert (last["kind"], last["reason"], last["author"], last["can_retry"]) == (
        "reject", "ORDER_TOTAL_INCORRECT", "person-2@x.test", True,
    )
    assert listed == last and read is False
    [first] = history
    assert (first["kind"], first["status"], first["error_code"]) == ("accept", "refused", "CHANNEL_REFUSED")
    assert "can_retry" not in first and first["finished_at"]


async def test_trying_again(panel) -> None:
    out = panel("""
await rappi("a"); await rappi("b"); await rappi("c");
const id = async (order) => (await actions(order)).at(-1).id;
const fail = async (order) => { await say(order, "accept", { minutes: 20 }); await close(order, "failed", "CHANNEL_UNAVAILABLE"); };
await fail("a");
const reader = await login(await person("read"));
const answers = [await again("a", await id("a"), reader), await again("a", randomUUID()), await again("a", "x"), await again("b", await id("a")),
  await again("a", await id("a")), await again("a", await id("a"))].map(code);
await fail("b");
const old = await id("b");
await fail("b");
await fail("c"); await pool.query(`UPDATE "order" SET respond_by = now() WHERE id = 'c'`);
const late = (await open("c")).body.channel_action.can_retry;
await close("a", "refused", "CHANNEL_REFUSED");
emit([answers, [await again("b", old), await again("c", await id("c")), await again("a", await id("a"))].map(code), late]);""")
    answers, too_late, can_retry = out
    missing = [404, "CHANNEL_ACTION_NOT_FOUND"]
    assert answers == [
        [403, "FORBIDDEN"], missing, missing, missing, [202, None], [409, "CHANNEL_ACTION_PENDING"],
    ]
    assert too_late == [
        [409, "CHANNEL_ACTION_NOT_ALLOWED"], [410, "ORDER_EXPIRED"], [409, "CHANNEL_ACTION_NOT_ALLOWED"],
    ]
    assert can_retry is False
