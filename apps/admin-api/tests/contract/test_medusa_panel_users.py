"""Users of a tenant: the list in its Medusa, and how the platform reads it."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from admin_api.core.config import get_settings
from admin_api.domain.operators import OperatorRole
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant
from tests.node_helpers import run_medusa
from tests.operator_helpers import open_session
from tests.tenant_db import tenant_database

USERS = "http://medusa-backend-demo:9000/internal/panel-users"
INSTANCE = ExternalRef("medusa-backend-demo")


def run(url: str, body: str):
    return run_medusa(
        f"""
const users = await load("api/internal/panel-users/route.ts");
const call = async (method, {{ headers = {{ "x-internal-token": "internal" }}, body }} = {{}}) => {{
  const out = {{ status: 200, body: null }};
  const res = {{ status(c) {{ out.status = c; return res; }}, json(b) {{ out.body = b; return res; }} }};
  await users[method]({{ headers, body }}, res);
  return out;
}};
{body}
""",
        {"DATABASE_URL": url, "MEDUSA_INTERNAL_TOKEN": "internal"},
    )


@pytest.mark.integration
async def test_the_list_of_medusa(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(
            """INSERT INTO panel_user
                   (email, role, password_hash, must_change_password, created_at,
                    password_expires_at, revoked_at)
               VALUES ('active@x.test', 'admin', 'hash-1', false, '2026-01-01', NULL, NULL),
                      ('new@x.test', 'write', 'hash-2', true, '2026-01-02', '2026-01-09', NULL),
                      ('gone@x.test', 'read', 'hash-3', true, '2026-01-03', NULL, '2026-01-04')"""
        )
        listed, rejected = run(url, """
emit([await call("GET"), await call("GET", { headers: {} })]);""")
    assert rejected["status"] == 401 and "users" not in rejected["body"]
    assert listed["status"] == 200
    assert "hash" not in json.dumps(listed) and "password_hash" not in json.dumps(listed)
    items = listed["body"]["users"]
    assert [(item["email"], item["role"], item["status"]) for item in items] == [
        ("active@x.test", "admin", "active"),
        ("new@x.test", "write", "pending"),
        ("gone@x.test", "read", "revoked"),
    ]
    assert set(items[0]) == {
        "id", "email", "role", "status", "password_expires_at", "created_at", "revoked_at",
    }
    assert items[0]["password_expires_at"] is None and items[0]["revoked_at"] is None
    assert items[1]["password_expires_at"].startswith("2026-01-")
    assert items[2]["revoked_at"].startswith("2026-01-")


@pytest.mark.integration
async def test_a_user_just_created_is_pending(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        created, listed = run(url, """
const body = { email: "Ana@X.test", role: "admin", password: "Tmp-secret" };
emit([await call("POST", { body }), await call("GET")]);""")
    assert created["status"] == 201
    [user] = listed["body"]["users"]
    assert (user["id"], user["email"], user["status"]) == (
        created["body"]["id"], "ana@x.test", "pending",
    )


# --- The adapter


@pytest.fixture
def medusa() -> MedusaAdapter:
    return MedusaAdapter(get_settings(), docker_runtime=None)


@respx.mock
async def test_the_adapter_sends_the_token_of_the_tenant(medusa) -> None:
    route = respx.get(USERS).respond(200, json={"users": [{"id": "1"}]})
    assert await medusa.list_panel_users(INSTANCE, internal_token="t") == [{"id": "1"}]
    assert route.calls.last.request.headers["x-internal-token"] == "t"


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(404, text="Cannot GET /internal/panel-users"), "MEDUSA_OUTDATED"),
        (httpx.Response(500), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(401, json={"code": "UNAUTHORIZED"}), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(200, text="<html>"), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(200, json=[]), "MEDUSA_UNAVAILABLE"),
        (httpx.ConnectError("down"), "MEDUSA_UNAVAILABLE"),
    ],
)
@respx.mock
async def test_an_instance_that_does_not_list(medusa, answer, code) -> None:
    respx.get(USERS).mock(side_effect=[answer])
    with pytest.raises(IntegrationError) as exc:
        await medusa.list_panel_users(INSTANCE, internal_token="t")
    assert exc.value.code == code


# --- The platform


async def test_a_reader_sees_the_users(
    client, db_session, session_factory, fake_stack, settings
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    _, headers = await open_session(session_factory, role=OperatorRole.READ)
    response = await client.get(f"/admin/tenants/{tenant.id}/users", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["limit"] == 3
    [user] = data["items"]
    assert user.pop("id") and user.pop("created_at")
    assert user == {
        "email": "admin@cliente-demo.example", "role": "admin", "status": "pending",
        "password_expires_at": None, "revoked_at": None,
    }
    detail = await client.get(f"/admin/tenants/{tenant.id}", headers=headers)
    assert "panel_users" not in detail.json()


@pytest.mark.parametrize(
    ("cause", "status", "code"),
    [
        ("MEDUSA_UNAVAILABLE", 503, "TENANT_INSTANCE_UNAVAILABLE"),
        ("MEDUSA_OUTDATED", 409, "TENANT_INSTANCE_OUTDATED"),
    ],
)
async def test_when_the_instance_does_not_answer(
    client, db_session, fake_stack, settings, monkeypatch, cause, status, code
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)

    async def fail(*_args, **_options):
        raise IntegrationError(cause, "internal address")

    monkeypatch.setattr(fake_stack.medusa, "list_panel_users", fail)
    response = await client.get(f"/admin/tenants/{tenant.id}/users", headers=ADMIN_HEADERS)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert "internal address" not in response.text


async def test_before_the_provisioning_ends(client, db_session) -> None:
    tenant = (await intake_tenant(db_session)).tenant
    assert tenant.status == TenantStatus.PROVISIONING
    response = await client.get(f"/admin/tenants/{tenant.id}/users", headers=ADMIN_HEADERS)
    assert (response.status_code, response.json()["code"]) == (409, "INVALID_TENANT_STATUS")
