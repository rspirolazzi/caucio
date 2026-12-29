"""What the merchant application tells to each person."""

from __future__ import annotations

import pytest

from tests.contract.test_user_panel_orders import ORDERS
from tests.dispatch_helpers import GATEWAY_DOWN
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

NOTICES = ORDERS + """
const { GET: read } = await load("api/panel/notices/route.ts");
const { POST: mark } = await load("api/panel/notices/read/route.ts");
const { GET: preferences, PUT: prefer } = await load("api/panel/me/preferences/route.ts");
const { recordIngestionFailure } = await load("services/notifications/events.ts");
const states = await load("services/order-state-transitions.ts");
const { runDispatch } = await load("services/notifications/dispatcher.ts");
const { gatewayClientFromEnv } = await load("services/notifications/gateway-client.ts");
const notices = async (as = token, query = {}) => (await call(read, { headers: bearer(as), query })).body;
const send = (body, as = token) => call(mark, { method: "POST", headers: bearer(as), body });
const kinds = async (as) => (await notices(as)).items.map((n) => [n.type, n.order_reference, n.read]);
const create = async (id, more) => {
  await add(id, more);
  await states.withTransaction(pool, (client) => states.insertCreationHistory(client,
    { id, canonical_status: "CREATED", state_catalog_version: 1, channel: "rappi" }, { channel: "rappi", eventId: `e-${id}` }));
};
const system = { type: "system", id: "system" };
const move = (id, to, actor = system) => states.transitionOrder(pool, id, to, { actor });
const failure = (count, hour = 10) => recordIngestionFailure(pool,
  { channel: "rappi", reason: "DELIVERY_EXHAUSTED", count, windowStart: new Date(`2026-01-01T${hour}:00:00Z`) });
"""


@pytest.fixture
async def panel(postgres_container):
    async with tenant_database(postgres_container) as (_connection, url):
        yield lambda body, **environment: run_panel(url, NOTICES + body, **environment)


async def test_they_do_not_wait_for_the_service_that_sends_emails(panel) -> None:
    out = panel("""
const [writer, reader, gone] = [await person("write"), await person("read"), await person("admin")];
await pool.query("UPDATE panel_user SET revoked_at = now() WHERE id = $1", [gone]);
await create("a");
await move("a", "IN_PREPARATION");
await move("a", "CANCELLED");
await failure(2);
const before = (await notices()).items;
await runDispatch(pool, gatewayClientFromEnv());
const rows = await pool.query("SELECT recipient_id, count(*)::int AS n FROM notification_delivery WHERE channel = 'in_app' GROUP BY 1");
emit({ before, same: JSON.stringify(before) === JSON.stringify((await notices()).items),
  writer: await kinds(await login(writer)), unread: (await notices()).unread,
  who: rows.rows.map((r) => [r.recipient_id === admin || r.recipient_id === writer, r.n]) });""",
        NOTIFICATIONS_GATEWAY_URL=GATEWAY_DOWN, NOTIFICATIONS_GATEWAY_TOKEN="t")
    failed, cancelled, created = out["before"]
    assert (failed["type"], failed["channel"], failed["reason"], failed["count"]) == (
        "ingestion.failed", "rappi", "DELIVERY_EXHAUSTED", 2,
    )
    assert failed["order_id"] is failed["order_reference"] is None
    assert (cancelled["type"], cancelled["order_id"], cancelled["order_reference"]) == (
        "order.cancelled", "a", "R-a",
    )
    assert (created["type"], created["channel"], created["count"], created["read"]) == (
        "order.created", "rappi", None, False,
    )
    assert out["same"] and out["unread"] == 3
    assert out["writer"] == [
        ["ingestion.failed", None, False], ["order.cancelled", "R-a", False],
        ["order.created", "R-a", False],
    ]
    # Neither who can only read nor who was revoked.
    assert out["who"] == [[True, 3], [True, 3]]


async def test_they_are_saved_with_what_happened_or_not_at_all(panel) -> None:
    out = panel("""
await add("a");
const row = { id: "a", canonical_status: "CREATED", state_catalog_version: 1, channel: "rappi" };
const fail = states.withTransaction(pool, async (client) => {
  await states.insertCreationHistory(client, row, { channel: "rappi", eventId: "e" });
  throw new Error("later");
});
const failed = await fail.catch((error) => error.message);
const none = await kinds();
await create("b");
// The same event again.
await states.withTransaction(pool, (client) => states.insertCreationHistory(client, { ...row, id: "b" }, { channel: "rappi", eventId: "e-b" }));
emit([failed, none, await kinds()]);""")
    assert out == ["later", [], [["order.created", "R-b", False]]]


async def test_what_a_person_did_is_already_read_for_that_person(panel) -> None:
    out = panel("""
const writer = await login(await person("write"));
await add("a"); await add("b");
await move("a", "CANCELLED", { type: "user", id: admin });
await move("b", "CANCELLED", { type: "user", id: "Person-1@x.test" });
emit([await kinds(), await kinds(writer), (await notices()).unread]);""")
    mine, other, unread = out
    assert mine == [["order.cancelled", "R-b", True], ["order.cancelled", "R-a", True]]
    assert [read for _type, _order, read in other] == [False, False] and unread == 0


async def test_with_the_merchant_suspended_they_are_kept_but_not_shown(panel) -> None:
    out = panel("""
await create("a");
await pool.query("UPDATE tenant_access SET suspended = true");
await create("b");
await pool.query("UPDATE tenant_access SET suspended = false");
const rows = await pool.query("SELECT status, reason FROM notification_delivery ORDER BY created_at");
// Without its row an order still has to be saved.
await pool.query("DELETE FROM tenant_access");
await create("c");
emit([await kinds(), (await notices()).unread, rows.rows.map(Object.values)]);""")
    shown, unread, rows = out
    assert [order for _type, order, _read in shown] == ["R-c", "R-a"] and unread == 2
    assert rows == [["delivered", None], ["suspended", "TENANT_SUSPENDED"]]


async def test_a_repeated_failure_only_grows(panel) -> None:
    out = panel("""
await failure(2);
const [first] = (await notices()).items;
await send({ ids: [first.id] });
await failure(7);
await failure(3);
const [second, ...rest] = (await notices()).items;
await failure(1, 11);
emit([first.count, second.count, first.id === second.id, second.read, rest.length, (await notices()).items.length]);""")
    assert out == [2, 7, True, True, 0, 2]


async def test_each_person_has_what_they_read(panel) -> None:
    out = panel("""
const writer = await login(await person("write"));
for (const id of ["a", "b", "c"]) await create(id);
const { items } = await notices();
const theirs = (await notices(writer)).items;
const out = { one: (await send({ ids: [items[0].id, items[0].id] })).body, other: (await notices(writer)).unread,
  // Somebody else's do not change.
  foreign: (await send({ ids: [theirs[1].id] })).body, foreign_up_to: (await send({ up_to: theirs[0].id })).body };
await create("d");
out.up_to = (await send({ up_to: items[0].id })).body;
out.left = await kinds();
out.writer = (await notices(writer)).unread;
out.when = (await pool.query("SELECT count(DISTINCT read_at)::int AS n FROM notification_delivery")).rows[0].n;
await send({ up_to: items[0].id });
out.repeated = (await pool.query("SELECT count(DISTINCT read_at)::int AS n FROM notification_delivery")).rows[0].n;
emit(out);""")
    assert out["one"] == {"unread": 2} and out["other"] == 3
    assert out["foreign"] == out["foreign_up_to"] == {"unread": 2}
    assert out["up_to"] == {"unread": 1}
    assert [(order, read) for _type, order, read in out["left"]] == [
        ("R-d", False), ("R-c", True), ("R-b", True), ("R-a", True),
    ]
    assert out["writer"] == 4
    assert out["when"] == out["repeated"] == 2


async def test_the_one_that_is_saved_later_appears_first(panel) -> None:
    """Its transaction started before, and `up_to` must not cover what nobody saw."""
    out = panel("""
await add("slow");
const row = { id: "slow", canonical_status: "CREATED", state_catalog_version: 1, channel: "rappi" };
await states.withTransaction(pool, async (client) => {
  await client.query("SELECT now()");
  await create("fast");
  await states.insertCreationHistory(client, row, { channel: "rappi", eventId: "s" });
});
emit((await notices()).items.map((n) => n.order_id));""")
    assert out == ["slow", "fast"]


async def test_pages_and_wrong_requests(panel) -> None:
    out = panel("""
for (let n = 0; n < 5; n++) await create(`o${n}`);
await pool.query("UPDATE notification_delivery SET created_at = '2026-05-10T12:00:00.123456Z' WHERE id IN (SELECT id FROM notification_delivery LIMIT 3)");
const seen = [];
let cursor;
do {
  const page = await notices(token, { limit: "2", ...(cursor && { cursor }) });
  seen.push(...page.items.map((n) => n.id));
  cursor = page.next_cursor;
} while (cursor);
const all = (await notices()).items.map((n) => n.id);
const id = all[0];
const bad = [undefined, {}, { ids: [] }, { ids: ["x"] }, { ids: id }, { ids: Array(101).fill(id) }, { ids: [id], up_to: id }, { up_to: 5 }, { up_to: null }, []];
const { writeCursor } = routes;
const wrong = await Promise.all([{ limit: "101" }, { cursor: "x" }, { cursor: writeCursor({ at: "2026-01-01T00:00:00.000000Z", id: "a" }) }]
  .map(async (query) => code(await call(read, { headers: bearer(token), query }))));
emit([seen.join() === all.join(), seen.length, (await Promise.all(bad.map((body) => send(body)))).map(code), wrong, (await notices()).unread]);""")
    same, total, bad, wrong, unread = out
    assert same and total == unread == 5
    assert bad == [[422, "INVALID_REQUEST"]] * 10 and wrong == [[422, "INVALID_REQUEST"]] * 3


async def test_they_last_90_days(panel) -> None:
    out = panel("""
const { applyRetention } = await load("services/notifications/retention.ts");
await create("past"); await create("new");
await pool.query("UPDATE notification_event SET processed_at = now(), occurred_at = now() - CASE order_id WHEN 'past' THEN interval '91 days' ELSE interval '89 days' END");
await applyRetention(pool);
emit(await kinds());""")
    assert out == [["order.created", "R-new", False]]


async def test_the_preferences_are_of_each_person(panel) -> None:
    out = panel("""
const other = await login(await person("write"));
const get = async (as) => (await call(preferences, { headers: bearer(as) })).body;
const put = (body, as = token) => call(prefer, { method: "PUT", headers: bearer(as), body });
const merchant = await load("services/notifications/merchant-preferences.ts");
const start = await get(token);
const saved = (await put({ email_enabled: false, sound_enabled: true })).body;
// The other route only knows about the email.
await merchant.setMerchantPreference(pool, admin, { email_enabled: true });
const bad = [{}, { email_enabled: true }, { email_enabled: true, sound_enabled: "yes" }, { email_enabled: true, sound_enabled: true, x: 1 }];
emit([start, saved, await get(token), await get(other), (await Promise.all(bad.map((body) => put(body)))).map(code)]);""")
    off = {"email_enabled": False, "sound_enabled": False}
    start, saved, both, other, bad = out
    assert start == other == off
    assert saved == {"email_enabled": False, "sound_enabled": True}
    assert both == {"email_enabled": True, "sound_enabled": True}
    assert bad == [[422, "INVALID_REQUEST"]] * 4
