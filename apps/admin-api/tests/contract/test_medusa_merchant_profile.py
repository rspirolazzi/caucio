"""Name of the merchant: kept by its Medusa, and what the consumers see of it."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from admin_api.core.config import get_settings
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from tests.dispatch_helpers import Gateway, Tenant
from tests.node_helpers import run_medusa
from tests.tenant_db import tenant_database

PROFILE = "http://medusa-backend-demo:9000/internal/merchant-profile"
INSTANCE = ExternalRef("medusa-backend-demo")
TOKEN = {"x-internal-token": "internal"}


def run(url: str, body: str, **environment: str):
    return run_medusa(
        f"""
const pool = database({json.dumps(url)});
const {{ loadMerchantName }} = await load("lib/merchant-profile.ts");
const {{ PUT }} = await load("api/internal/merchant-profile/route.ts");
const {{ tenantAccessGate }} = await load("lib/tenant-access.ts");
const respond = async (call) => {{
  const out = {{ status: 200, body: null, passed: false }};
  const res = {{ status(c) {{ out.status = c; return res; }}, json(b) {{ out.body = b; return res; }},
                 end() {{ return res; }} }};
  await call(res, () => {{ out.passed = true; }});
  return out;
}};
const put = (body, headers = {json.dumps(TOKEN)}) => respond((res) => PUT({{ body, headers }}, res));
const gate = (method, originalUrl, headers = {json.dumps(TOKEN)}) =>
  respond((res, next) => tenantAccessGate(pool)({{ method, originalUrl, headers }}, res, next));
{body}
""",
        {"DATABASE_URL": url, "MEDUSA_INTERNAL_TOKEN": "internal", **environment},
    )


@pytest.mark.integration
async def test_the_name_of_the_container_is_used_until_it_changes(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        environment = {"MERCHANT_NAME": "Del alta", "TENANT_SLUG": "demo"}
        before, first, repeated, after = run(url, """
emit([await loadMerchantName(pool), await put({ name: "  Pizzería Sur " }),
      await put({ name: "Pizzería Sur" }), await loadMerchantName(pool)]);""", **environment)
        assert (before, after) == ("Del alta", "Pizzería Sur")
        assert first["status"] == repeated["status"] == 204
        # Also if the row is missing.
        await connection.execute("DELETE FROM merchant_profile")
        missing, _, restored = run(url, """
emit([await loadMerchantName(pool), await put({ name: "Otra" }), await loadMerchantName(pool)]);""",
                                   MERCHANT_NAME="", TENANT_SLUG="demo")
        assert (missing, restored) == ("demo", "Otra")
        assert await connection.fetchval("SELECT count(*) FROM merchant_profile") == 1


@pytest.mark.integration
async def test_what_is_not_a_name(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        invalid, unauthorized, longest = run(url, """
const invalid = [];
for (const body of [undefined, {}, { name: "" }, { name: "  " }, { name: 7 }, { name: null },
                    { name: "a\\0b" }, { name: "😀".repeat(256) }, { name: "a", slug: "b" }])
  invalid.push(await put(body));
emit([invalid, await put({ name: "x" }, {}), await put({ name: "😀".repeat(255) })]);""")
        assert [(item["status"], item["body"]["code"]) for item in invalid] == [
            (422, "INVALID_MERCHANT_PROFILE")
        ] * 9
        assert unauthorized["status"] == 401
        assert longest["status"] == 204
        assert await connection.fetchval("SELECT name FROM merchant_profile") == "😀" * 255


@pytest.mark.integration
async def test_it_can_change_while_suspended(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute("UPDATE tenant_access SET suspended = true")
        operator, person, other = run(url, """
emit([await gate("PUT", "/internal/merchant-profile"),
      await gate("PUT", "/internal/merchant-profile",
                 { "x-internal-token": "internal", "x-actor-id": "someone" }),
      await gate("PUT", "/internal/merchant-profile/other")]);""")
        assert operator["passed"]
        assert (person["passed"], person["status"]) == (False, 403)
        assert (other["passed"], other["status"]) == (False, 503)


@pytest.mark.integration
async def test_the_notices_and_the_tracking_page_use_it(postgres_container) -> None:
    gateway = Gateway()
    try:
        async with tenant_database(postgres_container) as (connection, url):
            tenant = Tenant(connection, url, gateway)
            await tenant.enable("email")
            await tenant.order("o1", email="ana@example.com")
            await tenant.order("o2", email="ana@example.com")
            await connection.execute(
                "WITH person AS (INSERT INTO panel_user (email, role, password_hash, must_change_password)"
                " VALUES ('owner@example.com', 'admin', 'x', false) RETURNING id)"
                " INSERT INTO panel_user_notification_preference (panel_user_id, email_enabled)"
                " SELECT id, true FROM person"
            )
            tracking = tenant.run("""
const { setMerchantName } = await load("lib/merchant-profile.ts");
const { getTracking } = await load("services/notifications/tracking.ts");
await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); await dispatch();
await setMerchantName(pool, "Nombre Nuevo");
await move("o2", "CANCELLED"); await wakeDispatcher(pool); await dispatch();
const link = await pool.query("SELECT order_id, consumer_id FROM tracking_link WHERE order_id = 'o1'");
const { order_id: orderId, consumer_id: consumerId } = link.rows[0];
emit(await getTracking(pool, null, { orderId, consumerId }));""")
        assert tracking["merchant_name"] == "Nombre Nuevo"
        sent = {}
        for delivery in gateway.deliveries:
            text = json.dumps(delivery["content"], ensure_ascii=False)
            sent.setdefault(delivery["recipient"]["kind"], []).append(text)
        old, new = sent["consumer"]
        assert "Pizzería Uno" in old and "Nombre Nuevo" not in old
        assert "Nombre Nuevo" in new and "Pizzería Uno" not in new
        assert sent["merchant"]
        assert not [text for text in sent["merchant"][-1:] if "Pizzería Uno" in text]
    finally:
        gateway.server.shutdown()
        gateway.server.server_close()


# --- The adapter


@pytest.fixture
def medusa() -> MedusaAdapter:
    return MedusaAdapter(get_settings(), docker_runtime=None)


@respx.mock
async def test_the_adapter_sends_the_name(medusa) -> None:
    route = respx.put(PROFILE).respond(204)
    await medusa.set_merchant_name(INSTANCE, "Pizzería Sur", internal_token="t")
    request = route.calls.last.request
    assert request.headers["x-internal-token"] == "t"
    assert json.loads(request.content) == {"name": "Pizzería Sur"}


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(404, text="Cannot PUT /internal/merchant-profile"), "MEDUSA_OUTDATED"),
        # An older instance does not let the route through while it is suspended.
        (httpx.Response(503, json={"code": "TENANT_SUSPENDED"}), "MEDUSA_OUTDATED"),
        (httpx.Response(503, json={"code": "ACCESS_STATE_UNAVAILABLE"}), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(401), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(200, text="<html>"), "MEDUSA_UNAVAILABLE"),
        (httpx.ConnectError("down"), "MEDUSA_UNAVAILABLE"),
    ],
)
@respx.mock
async def test_an_instance_that_does_not_change_it(medusa, answer, code) -> None:
    respx.put(PROFILE).mock(side_effect=[answer])
    with pytest.raises(IntegrationError) as exc:
        await medusa.set_merchant_name(INSTANCE, "x", internal_token="t")
    assert exc.value.code == code
