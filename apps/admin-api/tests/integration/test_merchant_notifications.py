"""Emails for the people who work in the business, against PostgreSQL and a recording gateway.

Their application has its own notices: see `test_user_panel_notices.py`.
"""

from __future__ import annotations

import json

import pytest
import yaml
from jsonschema import Draft202012Validator

from admin_api.services.notifications.gateway import PLATFORM_EMAIL
from tests.dispatch_helpers import GATEWAY_DOWN, Gateway, Tenant
from tests.node_helpers import ROOT, run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

CONTRACTS = ROOT / "specs/004-order-notifications/contracts"
CONTRACT = yaml.safe_load((CONTRACTS / "gateway.openapi.yaml").read_text("utf-8"))
BUYER = "ana.perez@example.com"
FAILURE = {
    "channel": "rappi", "reason": "DELIVERY_EXHAUSTED", "count": 2,
    "window_start": "2026-01-01T10:00:00+00:00",
}


class Merchants(Tenant):
    async def add_users(self) -> dict[str, str]:
        self.users = {
            role: str(await self.connection.fetchval(
                "INSERT INTO panel_user (email, role, password_hash, must_change_password)"
                " VALUES ($1, $2, 'x', false)"
                " RETURNING id", f"{role}@shop.example", role,
            ))
            for role in ("admin", "write", "read")
        }
        return self.users

    async def turn_on_email(self, *roles: str) -> None:
        for role in roles:
            await self.connection.execute(
                "INSERT INTO panel_user_notification_preference (panel_user_id, email_enabled)"
                " VALUES ($1::uuid, true)", self.users[role],
            )

    async def emails(self) -> list[dict]:
        return [
            row for row in await self.rows()
            if row["recipient_type"] == "merchant" and row["channel"] == "email"
        ]

    def call(self, path: str, *requests: dict) -> list[tuple[int, dict | None]]:
        """Each request has method, actor (a role, an id or None), token and body."""
        items = [
            {
                "method": request.get("method", "POST"), "body": request.get("body"),
                "headers": {
                    "x-internal-token": request.get("token", "internal"),
                    **({"x-actor-id": self.users.get(actor, actor)}
                       if (actor := request.get("actor")) else {}),
                },
            }
            for request in requests
        ]
        return [tuple(item) for item in run_medusa(
            f"""
const route = await load({json.dumps(f"api/internal/notifications/{path}/route.ts")});
const out = [];
for (const item of {json.dumps(items)}) {{
  let status = 200, body = null;
  const res = {{ status(c) {{ status = c; return res; }}, json(b) {{ body = b; return res; }}, send() {{ return res; }} }};
  await route[item.method](item, res);
  out.push([status, body]);
}}
emit(out);""",
            {"DATABASE_URL": self.url, "MEDUSA_INTERNAL_TOKEN": "internal"},
        )]


@pytest.fixture
def gateway():
    server = Gateway()
    yield server
    server.server.shutdown()
    server.server.server_close()


@pytest.fixture
async def tenant(postgres_container, gateway):
    async with tenant_database(postgres_container) as (connection, url):
        tenant = Merchants(connection, url, gateway)
        await tenant.add_users()
        yield tenant


CANCEL = 'await move("o1", "CANCELLED"); await wakeDispatcher(pool); await dispatch(); emit(1);'


async def test_only_admin_and_write_and_the_email_of_who_turned_it_on(tenant, gateway) -> None:
    await tenant.turn_on_email("write", "read")
    # The buyer has no contact and the merchant has no channel of its own.
    await tenant.order("o1")
    tenant.run(CANCEL)
    [item] = gateway.deliveries
    assert item["channel"] == "email"
    validator = Draft202012Validator(
        {"$ref": "#/components/schemas/DeliveryRequest", "components": CONTRACT["components"]}
    )
    validator.validate(item)
    assert item["event_type"] == "order.cancelled"
    assert "R-o1" in item["content"]["body"] and "Rappi" in item["content"]["body"]
    assert "action_url" not in item["content"]
    assert item["recipient"] == {
        "kind": "merchant", "id": tenant.users["write"], "email": "write@shop.example",
    }
    assert PLATFORM_EMAIL == "platform-email"
    [email] = await tenant.emails()
    assert email["status"] == "sent" and "write@" not in email["destination_masked"]


async def test_a_new_order_is_told_and_a_change_of_state_is_not(tenant, gateway) -> None:
    await tenant.turn_on_email("admin", "write")
    await tenant.order("o1", email=BUYER)
    tenant.run("""
const { insertOrderEvent } = await load("services/notifications/events.ts");
const client = await pool.connect();
await insertOrderEvent(client, {
  historyId: "h1", orderId: "o1", fromStatus: null, toStatus: "READY",
  catalogVersion: 1, salesChannel: "rappi", occurredAt: null,
});
client.release();
await wakeDispatcher(pool); await dispatch();
await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); await dispatch();
emit(1);""")
    assert {item["event_type"] for item in gateway.deliveries} == {"order.created"}
    assert {item["recipient"]["id"] for item in gateway.deliveries} == {
        tenant.users["admin"], tenant.users["write"],
    }
    assert BUYER not in json.dumps(gateway.deliveries)


async def test_the_role_is_checked_before_each_attempt(tenant, gateway) -> None:
    await tenant.turn_on_email("admin", "write")
    await tenant.order("o1")
    tenant.run(CANCEL, gateway_url=GATEWAY_DOWN)
    await tenant.connection.execute("UPDATE panel_user SET role = 'read' WHERE role = 'admin'")
    await tenant.connection.execute("DELETE FROM panel_user WHERE role = 'write'")
    await tenant.advance(10)
    tenant.run("await dispatch(); emit(1);")
    assert [(row["status"], row["reason"]) for row in await tenant.emails()] == [
        ("failed", "RECIPIENT_REVOKED")
    ] * 2
    assert gateway.deliveries == []


async def test_a_revoked_user_gets_no_notices_and_has_no_permissions(tenant, gateway) -> None:
    await tenant.turn_on_email("admin", "write")
    await tenant.order("o1")
    tenant.run(CANCEL, gateway_url=GATEWAY_DOWN)
    await tenant.connection.execute("UPDATE panel_user SET revoked_at = now() WHERE role = 'write'")
    await tenant.advance(10)
    tenant.run("await dispatch(); emit(1);")
    revoked = [row for row in await tenant.emails() if row["recipient_id"] == tenant.users["write"]]
    assert revoked and {(row["status"], row["reason"]) for row in revoked} == {
        ("failed", "RECIPIENT_REVOKED")
    }
    # What happens later is not even prepared for that person.
    tenant.call("ingestion-failures", {"body": FAILURE})
    tenant.run("await wakeDispatcher(pool); await dispatch(); emit(1);")
    assert {item["recipient"]["id"] for item in gateway.deliveries} == {tenant.users["admin"]}
    [(status, body)] = tenant.call("me/preferences", {"method": "GET", "actor": "write"})
    assert (status, body["code"]) == (403, "FORBIDDEN")


async def test_a_temporary_password_has_to_be_changed_first(tenant) -> None:
    await tenant.connection.execute("UPDATE panel_user SET must_change_password = true")
    for method, body in (("GET", None), ("PUT", {"email_enabled": True})):
        [(status, answer)] = tenant.call(
            "me/preferences", {"method": method, "actor": "admin", "body": body}
        )
        assert (status, answer["code"]) == (403, "PASSWORD_CHANGE_REQUIRED")


async def test_failures_are_grouped_and_have_no_data_of_the_buyer(tenant, gateway) -> None:
    await tenant.turn_on_email("admin", "write")
    later = {**FAILURE, "window_start": "2026-01-01T11:00:00Z"}
    answers = tenant.call(
        "ingestion-failures",
        {"body": FAILURE},
        {"body": {**FAILURE, "count": 5, "window_start": "2026-01-01T07:59:00-03:00"}},
        {"body": FAILURE},
        {"body": later},
    )
    assert [status for status, _ in answers] == [202] * 4
    events = await tenant.connection.fetch(
        "SELECT dedupe_key, order_id, payload FROM notification_event ORDER BY dedupe_key"
    )
    assert [row["dedupe_key"] for row in events] == [
        "ingestion:rappi:DELIVERY_EXHAUSTED:2026-01-01T10Z",
        "ingestion:rappi:DELIVERY_EXHAUSTED:2026-01-01T11Z",
    ]
    assert json.loads(events[0]["payload"])["count"] == 5
    assert events[0]["order_id"] is None
    tenant.run("await wakeDispatcher(pool); await dispatch(); emit(1);")
    assert len(gateway.deliveries) == 4
    for item in gateway.deliveries:
        assert item["event_type"] == "ingestion.failed"
        assert "Rappi" in item["content"]["body"] and "Pizzería Uno" in item["content"]["body"]
        assert "{" not in item["content"]["body"] + item["content"]["subject"]


async def test_the_failure_route_accepts_only_codes_from_the_platform(tenant) -> None:
    bad = [
        None, [], {}, {**FAILURE, "email": BUYER}, {**FAILURE, "reason": f"Failed for {BUYER}"},
        {**FAILURE, "channel": "x" * 65}, {**FAILURE, "count": 0}, {**FAILURE, "count": 1.5},
        {**FAILURE, "count": "1"}, {**FAILURE, "window_start": "yesterday"},
        {**FAILURE, "window_start": "2026-13-01T00:00:00Z"},
    ]
    answers = tenant.call(
        "ingestion-failures", {"token": "wrong", "body": FAILURE}, *({"body": body} for body in bad)
    )
    assert [status for status, _ in answers] == [401] + [422] * len(bad)
    assert await tenant.connection.fetchval("SELECT count(*) FROM notification_event") == 0


async def test_rejected_keys_are_told_once_an_hour(tenant, gateway) -> None:
    await tenant.turn_on_email("admin")
    answers = tenant.call(
        "credentials-rejected",
        *({"body": {"channel": channel}} for channel in ("rappi", "rappi", "pedidosya")),
        {"token": "wrong", "body": {"channel": "rappi"}},
        *({"body": body} for body in (None, {}, {"channel": "A b"}, {"channel": "rappi", "x": 1})),
    )
    assert [status for status, _ in answers] == [202] * 3 + [401] + [422] * 4
    tenant.run("await wakeDispatcher(pool); await dispatch(); emit(1);")
    assert len(gateway.deliveries) == 2
    for item, name in zip(
        sorted(gateway.deliveries, key=lambda item: item["content"]["subject"]),
        ("PedidosYa", "Rappi"), strict=True,
    ):
        assert item["event_type"] == "channel.credentials_rejected"
        assert name in item["content"]["subject"] and "Pizzería Uno" in item["content"]["body"]
        assert "{" not in item["content"]["body"] + item["content"]["subject"]


async def test_each_person_changes_only_their_own_preference(tenant) -> None:
    answers = tenant.call(
        "me/preferences",
        {"method": "GET", "actor": "admin"},
        {"method": "PUT", "actor": "admin", "body": {"email_enabled": True}},
        {"method": "GET", "actor": "admin"},
        {"method": "GET", "actor": "write"},
        {"method": "PUT", "actor": "admin", "body": {"email_enabled": False}},
        {"method": "GET", "actor": "admin"},
        {"method": "PUT", "actor": "admin", "body": {"email_enabled": "yes"}},
        {"method": "PUT", "actor": "admin", "body": {"email_enabled": True, "user": "x"}},
        {"method": "GET", "actor": "read"},
        {"method": "PUT", "actor": "read", "body": {"email_enabled": True}},
        {"method": "GET", "actor": "admin", "token": "wrong"},
    )
    on, off = {"email_enabled": True}, {"email_enabled": False}
    assert answers[:6] == [(200, off), (200, on), (200, on), (200, off), (200, off), (200, off)]
    assert [status for status, _ in answers[6:]] == [422, 422, 403, 403, 401]
