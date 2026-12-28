from __future__ import annotations

import json
import uuid

import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.node_helpers import ROOT, run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

CONTRACT = yaml.safe_load(
    (ROOT / "specs/004-order-notifications/contracts/medusa-notifications.openapi.yaml").read_text("utf-8")
)


def assert_schema(name: str, payload: dict) -> None:
    Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": CONTRACT["components"]}
    ).validate(payload)


class Tenant:
    def __init__(self, connection, url: str) -> None:
        self.connection, self.url = connection, url
        self.users: dict[str, str] = {}

    async def fill(self) -> list[str]:
        """Seven deliveries, the last three created at the same time. Returns the ids."""
        for role in ("admin", "write", "read"):
            self.users[role] = str(await self.connection.fetchval(
                "INSERT INTO panel_user (email, role, password_hash, must_change_password)"
                " VALUES ($1, $2, 'x', false)"
                " RETURNING id", f"{role}@example.com", role,
            ))
        ids = []
        for number in range(7):
            event = await self.connection.fetchval(
                "INSERT INTO notification_event (type, dedupe_key, order_id, to_status)"
                " VALUES ('order.status_changed', $1, $2, 'READY') RETURNING id",
                f"k{number}", f"o{number % 2}",
            )
            ids.append(str(await self.connection.fetchval(
                "INSERT INTO notification_delivery (event_id, recipient_type, recipient_id,"
                " channel, status, reason, destination_masked, expires_at, created_at)"
                " VALUES ($1, 'consumer', 'c', 'email', $2, $3, 'a***@example.com', now(),"
                " '2026-01-01T00:00:00.123456Z'::timestamptz + $4 * interval '1 microsecond')"
                " RETURNING id",
                event, "failed" if number == 0 else "delivered",
                "PROVIDER_REJECTED" if number == 0 else None, min(number, 4),
            )))
        return ids

    def get(self, *requests: dict) -> list[tuple[int, dict]]:
        """Each request has query, actor (a role or an id) and token."""
        items = [
            {
                "query": request.get("query", {}),
                "headers": {
                    "x-internal-token": request.get("token", "internal"),
                    **({"x-actor-id": self.users.get(actor, actor)}
                       if (actor := request.get("actor", "admin")) else {}),
                },
            }
            for request in requests
        ]
        return [tuple(item) for item in run_medusa(
            f"""
const {{ GET }} = await load("api/internal/notifications/deliveries/route.ts");
const out = [];
for (const item of {json.dumps(items)}) {{
  let status = 200, body = null;
  const res = {{ status(c) {{ status = c; return res; }}, json(b) {{ body = b; return res; }} }};
  await GET(item, res);
  out.push([status, body]);
}}
emit(out);""",
            {"DATABASE_URL": self.url, "MEDUSA_INTERNAL_TOKEN": "internal"},
        )]


@pytest.fixture
async def tenant(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        yield Tenant(connection, url)


async def test_only_admin(tenant) -> None:
    await tenant.fill()
    results = tenant.get(
        *[{"actor": actor} for actor in ("write", "read", None, str(uuid.uuid4()))],
        {"token": "wrong"},
    )
    assert [status for status, _ in results] == [403, 403, 403, 403, 401]
    for _, body in results:
        assert_schema("Error", body)


async def test_newest_first_with_the_result_and_a_masked_destination(tenant) -> None:
    ids = await tenant.fill()
    [(status, body)] = tenant.get({})
    assert status == 200 and body["next_cursor"] is None
    assert len(body["items"]) == 7
    for item in body["items"]:
        assert_schema("Delivery", item)
        assert item["destination_masked"] == "a***@example.com"
    assert [item["id"] for item in body["items"]][3:] == ids[3::-1]
    assert body["items"][-1]["reason"] == "PROVIDER_REJECTED"


async def test_filters(tenant) -> None:
    ids = await tenant.fill()
    results = tenant.get(
        {"query": {"status": "failed"}}, {"query": {"order_id": "o1"}},
        {"query": {"delivery_id": ids[3]}}, {"query": {"status": "failed", "order_id": "o1"}},
        {"query": {"delivery_id": str(uuid.uuid4())}},
    )
    found = [{item["id"] for item in body["items"]} for _, body in results]
    assert found == [{ids[0]}, {ids[1], ids[3], ids[5]}, {ids[3]}, set(), set()]


async def test_pages_have_every_delivery_once(tenant) -> None:
    ids = await tenant.fill()
    seen, cursor = [], None
    for _ in range(4):
        query = {"limit": "2", **({"cursor": cursor} if cursor else {})}
        [(status, body)] = tenant.get({"query": query})
        assert status == 200
        seen += [item["id"] for item in body["items"]]
        cursor = body["next_cursor"]
    assert cursor is None
    assert len(seen) == 7 and set(seen) == set(ids)


async def test_invalid_requests(tenant) -> None:
    await tenant.fill()
    queries = [
        {"limit": "0"}, {"limit": "201"}, {"limit": "x"}, {"status": "lost"}, {"status": ["sent"]},
        {"delivery_id": "1"}, {"cursor": "x"}, {"cursor": "e30"}, {"order_id": ""},
        # An impossible date with a valid shape.
        {"cursor": "eyJjcmVhdGVkX2F0IjoiMjAyNi05OS0wMVQwMDowMDowMC4wMDAwMDBaIiwiaWQiOiIzZjBjMWQ3YS0wZDViLTRhNTMtOWI4ZS0wYTRhNGYxZDJjM2IifQ"},
    ]
    for status, body in tenant.get(*[{"query": query} for query in queries]):
        assert status == 422
        assert_schema("Error", body)
