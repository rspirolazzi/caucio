"""Changes of the users of a tenant, as the panel asks for them."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from admin_api.domain.activity import ActivityOutcome, ActivityTarget, OperatorActivity
from admin_api.domain.provisioning import SecretReference
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.protocols import IntegrationError
from tests.helpers import ADMIN_HEADERS, active_tenant


@pytest.fixture
async def users(client, db_session, fake_stack, settings):
    """`users(method, path, body)` calls the API for a tenant with its first user."""
    tenant = await active_tenant(db_session, client, fake_stack, settings)

    async def call(method: str, path: str = "", body: dict | None = None):
        return await client.request(
            method, f"/admin/tenants/{tenant.id}/users{path}", json=body, headers=ADMIN_HEADERS
        )

    call.tenant = tenant
    call.stored = fake_stack.state.medusa_users[str(tenant.id)]
    return call


def _error(response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


async def _activity(db_session) -> list[OperatorActivity]:
    rows = await db_session.execute(
        select(OperatorActivity)
        .where(OperatorActivity.target_type == ActivityTarget.PANEL_USER)
        .order_by(OperatorActivity.occurred_at)
    )
    return list(rows.scalars())


async def test_the_password_is_shown_once(users, db_session, capsys) -> None:
    created = await users("POST", body={"email": "Ana@Example.com", "role": "write"})
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    data = created.json()
    first, user = data["temporary_password"], data["user"]
    assert len(first) >= 12 and users.stored[-1]["password"] == first
    assert (user["email"], user["role"], user["status"]) == ("ana@example.com", "write", "pending")
    left = datetime.fromisoformat(data["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < left <= timedelta(days=7)

    reset = await users("POST", f"/{user['id']}/temporary-password")
    assert reset.status_code == 200, reset.text
    second = reset.json()["temporary_password"]
    assert second != first and users.stored[-1]["password"] == second

    listed = await users("GET")
    activity = await _activity(db_session)
    assert [(row.action, row.target_type, row.target_id, row.outcome) for row in activity] == [
        (action, ActivityTarget.PANEL_USER, user["id"], ActivityOutcome.SUCCEEDED)
        for action in ("createTenantUser", "resetTenantUserPassword")
    ]
    secrets = (await db_session.execute(select(SecretReference))).scalars()
    kept = json.dumps([
        [{column.name: str(getattr(row, column.name)) for column in row.__table__.columns}
         for row in (*activity, *secrets)],
        listed.json(),
    ])
    output = capsys.readouterr()
    for password in (first, second):
        assert password not in kept + output.out + output.err
    assert "ana@example.com" not in output.out + output.err


async def test_up_to_the_limit(users) -> None:
    for name in ("b", "c"):
        assert (await users("POST", body={"email": f"{name}@example.com", "role": "read"})).is_success
    body = {"email": "d@example.com", "role": "read"}
    assert _error(await users("POST", body=body)) == (422, "MAX_USERS_REACHED")
    repeated = {"email": "B@example.com", "role": "read"}
    assert _error(await users("POST", body=repeated)) == (409, "USER_ALREADY_EXISTS")

    last = users.stored[-1]["id"]
    for _ in range(2):
        assert (await users("DELETE", f"/{last}")).status_code == 204
    assert (await users("POST", body=body)).status_code == 201
    listed = (await users("GET")).json()["items"]
    assert [item["status"] for item in listed] == ["pending", "pending", "revoked", "pending"]
    for method, path, sent in (
        ("PATCH", "", {"role": "admin", "expected_role": "read"}),
        ("POST", "/temporary-password", None),
    ):
        assert _error(await users(method, f"/{last}{path}", sent)) == (404, "PANEL_USER_NOT_FOUND")


async def test_the_role_that_the_operator_saw(users) -> None:
    path = f"/{users.stored[0]['id']}"
    changed = await users("PATCH", path, {"role": "read", "expected_role": "admin"})
    assert (changed.status_code, changed.json()["role"]) == (200, "read")
    stale = await users("PATCH", path, {"role": "write", "expected_role": "admin"})
    assert _error(stale) == (409, "STALE_DATA")
    assert users.stored[0]["role"] == "read"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (TenantStatus.SUSPENDED, "TENANT_SUSPENDED"),
        (TenantStatus.PROVISIONING_FAILED, "INVALID_TENANT_STATUS"),
    ],
)
async def test_a_tenant_that_is_not_active(users, db_session, status, code) -> None:
    before = json.dumps(users.stored)
    users.tenant.status = status
    await db_session.commit()
    path = f"/{users.stored[0]['id']}"
    for method, target, body in (
        ("POST", "", {"email": "ana@example.com", "role": "read"}),
        ("PATCH", path, {"role": "read", "expected_role": "admin"}),
        ("DELETE", path, None),
        ("POST", f"{path}/temporary-password", None),
    ):
        assert _error(await users(method, target, body)) == (409, code)
    assert json.dumps(users.stored) == before


async def test_an_older_instance_is_not_changed(users, fake_stack, monkeypatch) -> None:
    """Its routes would replace a password, or answer that they deleted somebody."""
    before = json.dumps(users.stored)

    async def outdated(*_args, **_options):
        raise IntegrationError("MEDUSA_OUTDATED", "internal text")

    monkeypatch.setattr(fake_stack.medusa, "list_panel_users", outdated)
    body = {"email": users.stored[0]["email"], "role": "read"}
    for response in (
        await users("POST", body=body), await users("DELETE", f"/{users.stored[0]['id']}")
    ):
        assert _error(response) == (409, "TENANT_INSTANCE_OUTDATED")
    assert json.dumps(users.stored) == before


async def test_invalid_requests(users) -> None:
    good = {"email": "ana@example.com", "role": "read"}
    for change in ({"email": "ana"}, {"role": "owner"}, {"password": "chosen-by-hand"}):
        assert (await users("POST", body={**good, **change})).status_code == 422
    assert _error(await users("DELETE", f"/{uuid.uuid4()}")) == (404, "PANEL_USER_NOT_FOUND")
    assert len(users.stored) == 1
