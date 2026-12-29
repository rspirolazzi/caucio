"""The notifications to the buyers, as the merchant manages them."""

from __future__ import annotations

import pytest
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from tests.contract.test_medusa_notification_channels import Gateway
from tests.node_helpers import ROOT
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

SECRET = "s3cr3t-value"
CONTRACTS = {
    f"http://specs.test/{path}": yaml.safe_load((ROOT / "specs" / path).read_text("utf-8"))
    for path in (
        "007-user-panel/contracts/user-panel.openapi.yaml",
        "004-order-notifications/contracts/medusa-notifications.openapi.yaml",
        "004-order-notifications/contracts/gateway.openapi.yaml",
    )
}

CHANNELS = """
const SECRET = "s3cr3t-value";
const SMTP = { host: "smtp.x.test", port: 465, secure: true, username: "shop", password: SECRET,
  from_email: "shop@x.test", from_name: "Shop" };
const { GET: LIST } = await load("api/panel/notification-channels/route.ts");
const { PATCH } = await load("api/panel/notification-channels/[channel]/route.ts");
const { PUT, DELETE } = await load("api/panel/notification-channels/[channel]/credentials/route.ts");
const { POST: TEST } = await load("api/panel/notification-channels/[channel]/test-message/route.ts");
const { GET: DELIVERIES } = await load("api/panel/deliveries/route.ts");
const { POST: SHARE, DELETE: REVOKE } = await load("api/panel/orders/[order_id]/tracking-link/route.ts");
const boss = await person("admin");
const token = await login(boss);
const logged = [];
for (const name of ["log", "info", "warn", "error"]) console[name] = (...parts) => logged.push(parts.join(" "));
const send = (handler, method, params = {}, body = undefined, query = {}, by = token) =>
  call(handler, { method, headers: bearer(by), params, body, query });
const list = async () => (await send(LIST, "GET")).body.items;
const save = (body = SMTP, channel = "email") => send(PUT, "PUT", { channel }, body);
const enable = (is_enabled, channel = "email") => send(PATCH, "PATCH", { channel }, { is_enabled });
const remove = (channel = "email") => send(DELETE, "DELETE", { channel });
const test = (destination, channel = "email") => send(TEST, "POST", { channel }, { destination });
const sent = async (query = {}) => send(DELIVERIES, "GET", {}, undefined, query);
const share = (order_id, by) => send(SHARE, "POST", { order_id }, undefined, {}, by);
const revoke = (order_id, by) => send(REVOKE, "DELETE", { order_id }, undefined, {}, by);
const activity = async () => (await pool.query("SELECT * FROM panel_activity ORDER BY occurred_at, id")).rows
  .filter((row) => row.action.startsWith("channel."));
const order = (id, customer = {}) => pool.query(
  `INSERT INTO "order" (id, channel, external_order_id, canonical_status, external_customer)
   VALUES ($1, 'rappi', 'R-' || $1, 'READY', $2)`, [id, customer]);
"""


def assert_schema(name: str, payload: dict) -> None:
    registry = Registry().with_resources(
        (uri, Resource.from_contents(contract, default_specification=DRAFT202012))
        for uri, contract in CONTRACTS.items()
    )
    reference = f"{next(iter(CONTRACTS))}#/components/schemas/{name}"
    Draft202012Validator({"$ref": reference}, registry=registry).validate(payload)


@pytest.fixture
def gateway():
    server = Gateway()
    yield server
    server.server.shutdown()
    server.server.server_close()


@pytest.fixture
async def panel(postgres_container, gateway):
    async with tenant_database(postgres_container) as (_connection, url):
        environment = {
            "NOTIFICATIONS_GATEWAY_URL": gateway.url, "NOTIFICATIONS_GATEWAY_TOKEN": "token",
            "TRACKING_BASE_URL": "http://track.localhost", "TRACKING_LINK_SECRET": "secret",
        }
        yield lambda body, **more: run_panel(url, CHANNELS + body, **{**environment, **more})


async def test_from_the_first_credentials_to_the_last(panel, gateway) -> None:
    out = panel("""
const first = await list();
const saved = await save();
const paused = await enable(false);
const replaced = await save({ ...SMTP, password: "0ther-secret" });
const resumed = await enable(true);
const tested = await test("Ana.Perez@x.test");
const removed = await remove();
const everything = (await pool.query("SELECT * FROM notification_channel")).rows;
emit({ first, saved, paused, replaced, resumed, tested, removed, last: await list(),
  activity: await activity(), everything, logged, boss });""")
    assert [item["channel"] for item in out["first"]] == ["email", "sms", "telegram"]
    assert not any(item["is_configured"] or item["is_enabled"] for item in out["first"])
    assert_schema("ChannelList", {"items": out["first"]})
    for name in ("saved", "paused", "replaced", "resumed"):
        assert out[name]["status"] == 200, name
        assert_schema("Channel", out[name]["body"])
        assert out[name]["body"]["sender"] == "shop@example.com"
    enabled = [out[name]["body"]["is_enabled"] for name in ("saved", "paused", "replaced", "resumed")]
    # Other credentials do not resume what the merchant paused.
    assert enabled == [True, False, False, True]
    assert out["tested"]["status"] == 202
    assert_schema("TestResult", out["tested"]["body"])
    assert out["tested"]["body"]["status"] == "delivered"
    assert (out["removed"]["status"], out["removed"]["body"]) == (204, None)
    assert out["last"][0]["is_configured"] is False and out["last"][0]["sender"] is None

    assert [(row["action"], row["result"]) for row in out["activity"]] == [
        (f"channel.{action}", "succeeded")
        for action in (
            "credentials_saved", "disabled", "credentials_saved", "enabled", "tested",
            "credentials_deleted",
        )
    ]
    assert {(row["actor_id"], row["target"]) for row in out["activity"]} == {(out["boss"], "email")}
    assert out["activity"][0]["correlation_id"] == out["saved"]["headers"]["X-Correlation-ID"]
    # The gateway received them, and nobody else kept them.
    sent = [c["body"]["credentials"]["password"] for c in gateway.calls if c["method"] == "PUT"]
    assert sent == [SECRET, "0ther-secret"]
    for text in (SECRET, "0ther-secret", "Ana.Perez"):
        assert text not in str(out)


async def test_a_failure_tells_why_without_the_secret(panel, gateway) -> None:
    gateway.replies["PUT credentials"] = (502, {"code": "PROVIDER_REJECTED", "message": SECRET})
    out = panel("""
const early = [await test("ana@x.test"), await enable(true)];
const rejected = await save();
emit({ early: early.map(code), rejected, list: await list(), activity: await activity(), logged });""")
    assert out["early"] == [[409, "CHANNEL_NOT_CONFIGURED"], [422, "CHANNEL_NOT_CONFIGURED"]]
    assert (out["rejected"]["status"], out["rejected"]["body"]["code"]) == (502, "PROVIDER_REJECTED")
    assert not out["list"][0]["is_configured"]
    assert [(r["action"], r["result"], r["error_code"]) for r in out["activity"]] == [
        ("channel.tested", "rejected", "CHANNEL_NOT_CONFIGURED"),
        ("channel.enabled", "rejected", "CHANNEL_NOT_CONFIGURED"),
        ("channel.credentials_saved", "failed", "PROVIDER_REJECTED"),
    ]
    assert SECRET not in str(out)


async def test_a_test_that_does_not_arrive(panel, gateway) -> None:
    gateway.replies["GET deliveries"] = (
        200, {"status": "failed_permanent", "reason": "CREDENTIALS_REJECTED"},
    )
    out = panel("""
await save();
const wrong = await test("not an address");
const failed = await test("ana@x.test");
emit({ wrong: code(wrong), failed: failed.body, sent: (await sent()).body,
  activity: (await activity()).slice(1).map((r) => [r.result, r.error_code]) });""")
    assert out["wrong"] == [422, "INVALID_RECIPIENT"]
    assert (out["failed"]["status"], out["failed"]["reason"]) == ("failed", "CREDENTIALS_REJECTED")
    assert out["activity"] == [
        ["rejected", "INVALID_RECIPIENT"], ["failed", "CREDENTIALS_REJECTED"],
    ]
    # A test is not something that a buyer missed.
    assert out["sent"] == {"items": [], "next_cursor": None}


async def test_what_is_not_accepted(panel, gateway) -> None:
    out = panel("""
const bodies = [await save([]), await save("x"), await enable("yes"),
  await send(PATCH, "PATCH", { channel: "email" }, { is_enabled: true, other: 1 }), await test(5), await test("a".repeat(256))];
const channels = [await save(SMTP, "in_app"), await enable(true, "fax"), await test("a@x.test", "in_app"), await remove("in_app")];
const queries = [await sent({ status: "lost" }), await sent({ limit: "0" }), await sent({ cursor: "x" }),
  await sent({ order_id: ["a", "b"] }), await sent({ order_id: "\\0" }), await sent({ status: ["failed", "x y"] })];
emit([bodies, channels, queries].map((group) => group.map(code)));""")
    bodies, channels, queries = out
    assert bodies == [[422, "INVALID_REQUEST"]] * 6
    assert channels == [[422, "INVALID_CHANNEL"]] * 4
    assert [status for status, _code in queries] == [422] * 6
    assert gateway.calls == []


async def test_without_the_gateway(panel) -> None:
    out = panel("emit([await save(), await remove(), await test('a@x.test')].map(code));",
                NOTIFICATIONS_GATEWAY_URL="")
    assert out == [[503, "PROVIDER_UNAVAILABLE"]] * 3


async def test_the_deliveries_are_only_the_ones_of_the_buyers(panel) -> None:
    out = panel("""
await order("o1"); await order("o2");
let minute = 0;
const deliver = async (order_id, type, channel, status, reason) => {
  const { id } = (await pool.query(`INSERT INTO notification_event (type, dedupe_key, order_id, processed_at)
    VALUES ('order.status_changed', gen_random_uuid()::text, $1, now()) RETURNING id`, [order_id])).rows[0];
  await pool.query(`INSERT INTO notification_delivery
    (event_id, recipient_type, recipient_id, channel, status, reason, attempts, expires_at, destination_masked, created_at)
    VALUES ($1, $2, 'someone', $3, $4, $5, 1, now(), 'a***@x.test', now() + $6 * interval '1 minute')`,
    [id, type, channel, status, reason, ++minute]);
};
await deliver("o1", "consumer", "email", "delivered", null);
await deliver("o1", "merchant", "email", "failed", "PROVIDER_REJECTED");
await deliver("o2", "consumer", "sms", "failed", "INVALID_RECIPIENT");
await deliver("o2", "consumer", "none", "unavailable", "NO_CHANNEL_AVAILABLE");
await deliver("o1", "consumer", "email", "expired", "SUPERSEDED");
const all = (await sent()).body;
const brief = (page) => page.items.map((item) => [item.order_reference, item.status]);
const first = (await sent({ limit: "3" })).body;
emit({ all, brief: brief(all), one: brief((await sent({ order_id: "o2" })).body),
  lost: brief((await sent({ status: ["failed", "unavailable"] })).body), done: brief((await sent({ status: "delivered" })).body),
  none: (await sent({ order_id: "nothing" })).body.items,
  pages: [first.items.length, brief((await sent({ limit: "3", cursor: first.next_cursor })).body)] });""")
    assert_schema("DeliveryPage", out["all"])
    assert out["brief"] == [
        ["R-o1", "expired"], ["R-o2", "unavailable"], ["R-o2", "failed"], ["R-o1", "delivered"],
    ]
    assert out["one"] == out["lost"] == [["R-o2", "unavailable"], ["R-o2", "failed"]]
    assert out["done"] == [["R-o1", "delivered"]] and out["none"] == []
    assert out["pages"] == [3, [["R-o1", "delivered"]]]


async def test_the_tracking_link(panel) -> None:
    out = panel("""
const { resolveTrackingToken } = await load("services/notifications/tracking-links.ts");
await order("o1", { email: "ana@x.test" });
await pool.query(`INSERT INTO "order" (id) VALUES ('draft')`);
const [writer, reader] = [await login(await person("write")), await login(await person("read"))];
const works = async ({ body }) => (await resolveTrackingToken(pool, "secret", body.url.split("#")[1])) !== null;
const first = await share("o1", writer), same = await share("o1", writer);
const before = await works(first);
const revoked = (await revoke("o1", writer)).status, again = (await revoke("o1", writer)).status;
const after = await works(first);
const next = await share("o1", writer);
emit({ first, same: same.body.url === first.body.url, revoked, again, works: [before, after, await works(next), await works(first)],
  reader: [code(await share("o1", reader)), code(await revoke("o1", reader))],
  missing: [code(await share("nothing")), code(await revoke("nothing")), code(await share("draft")), code(await share("a b"))] });""")
    assert out["first"]["status"] == 200
    assert_schema("TrackingLink", out["first"]["body"])
    assert out["first"]["body"]["url"].startswith("http://track.localhost/demo#")
    assert out["same"] and (out["revoked"], out["again"]) == (204, 204)
    assert out["works"] == [True, False, True, False]
    assert out["reader"] == [[403, "FORBIDDEN"]] * 2
    assert out["missing"] == [[404, "ORDER_NOT_FOUND"]] * 4


async def test_without_the_tracking_page(panel) -> None:
    out = panel('await order("o1"); emit(code(await share("o1")));', TRACKING_BASE_URL="")
    assert out == [503, "TRACKING_NOT_CONFIGURED"]
