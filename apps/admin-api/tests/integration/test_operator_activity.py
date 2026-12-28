from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.api import deps
from admin_api.api.deps import get_session, get_session_factory
from admin_api.api.v1 import admin_tenants
from admin_api.domain.activity import (
    ActivityOutcome,
    ActivityReference,
    ActivityTarget,
    OperatorActivity,
)
from admin_api.domain.operators import Operator, OperatorRole
from admin_api.domain.tenant import Tenant
from admin_api.main import app
from tests.operator_helpers import open_session
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration

TENANT = {
    "name": "Pizzería Sur",
    "country_code": "AR",
    "plan_code": "starter",
    "channels": ["rappi"],
    "initial_users": [{"email": "owner@merchant.example", "role": "admin"}],
}


@pytest.fixture
async def sessions(postgres_container):
    """The trigger and the isolation between transactions need PostgreSQL."""
    alembic(postgres_container, "upgrade", "head")
    engine = create_async_engine(platform_url(postgres_container))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def panel(client, sessions):
    """The client of the other tests, with its database replaced."""

    async def session():
        async with sessions() as opened:
            yield opened

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_session_factory] = lambda: sessions
    return client


async def entries(sessions) -> list[OperatorActivity]:
    async with sessions() as session:
        rows = await session.execute(select(OperatorActivity).order_by(OperatorActivity.occurred_at))
        return list(rows.scalars())


async def create(panel, headers, **changes):
    return await panel.post(
        "/admin/tenants",
        json={**TENANT, **changes},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )


async def test_an_action_keeps_author_tenant_and_operation(panel, sessions) -> None:
    operator_id, headers = await open_session(sessions)
    response = await create(panel, {**headers, "X-Correlation-ID": "ref-1"})
    assert response.status_code == 201, response.text
    [entry] = await entries(sessions)
    async with sessions() as session:
        operator = await session.get(Operator, operator_id)
        tenant = (await session.execute(select(Tenant))).scalar_one()
    assert (entry.actor, entry.action) == (operator.email, "createTenant")
    assert (entry.outcome, entry.error_code) == (ActivityOutcome.SUCCEEDED, None)
    assert entry.tenant_id == tenant.id
    assert entry.reference_type == ActivityReference.PROVISIONING_ATTEMPT
    assert str(entry.reference_id) == response.json()["current_attempt"]["attempt_id"]
    assert entry.correlation_id == response.headers["X-Correlation-ID"] == "ref-1"
    # The author of the change is the same person.
    assert tenant.created_by == operator.email
    # Reading is not an action.
    await panel.get(f"/admin/tenants/{tenant.id}", headers=headers)
    assert len(await entries(sessions)) == 1


async def test_rejected_actions(panel, sessions) -> None:
    _, headers = await open_session(sessions)
    _, reader = await open_session(sessions, role=OperatorRole.READ)
    tenant_id = (await create(panel, headers)).json()["tenant_id"]
    base = f"/admin/tenants/{tenant_id}"
    missing = uuid.uuid4()
    secret = "hmac-secret-that-must-not-be-stored"
    for method, url, who, body in (
        ("POST", f"{base}/suspend", reader, {"reason": "No payment"}),
        ("POST", f"{base}/suspend", headers, {}),
        ("POST", f"{base}/suspend", headers, {"reason": "No payment"}),
        ("POST", f"/admin/tenants/{missing}/suspend", headers, {"reason": "No payment"}),
        ("PUT", f"{base}/channels/rappi/source-config", headers, {"hmac_secret": secret}),
        ("PUT", f"{base}/channels/{secret}/source-config", headers, {"hmac_secret": secret}),
        ("PUT", f"/admin/tenants/{secret}/channels/rappi/source-config", headers, {}),
    ):
        response = await panel.request(method, url, headers=who, json=body)
        assert response.status_code >= 400
    stored = (await entries(sessions))[1:]
    assert {entry.outcome for entry in stored} == {ActivityOutcome.REJECTED}
    assert [(entry.error_code, str(entry.tenant_id), entry.target_id) for entry in stored] == [
        ("FORBIDDEN", tenant_id, None),
        ("VALIDATION_ERROR", tenant_id, None),
        ("INVALID_TENANT_STATUS", tenant_id, None),
        ("TENANT_NOT_FOUND", "None", None),
        (stored[4].error_code, tenant_id, "rappi"),
        ("VALIDATION_ERROR", tenant_id, None),
        ("VALIDATION_ERROR", "None", "rappi"),
    ]
    assert stored[4].target_type == ActivityTarget.CHANNEL
    assert secret not in repr([vars(entry) for entry in stored])


async def test_nothing_happens_if_it_cannot_be_recorded(panel, sessions, monkeypatch) -> None:
    async def broken(*_args) -> None:
        raise ConnectionError

    _, headers = await open_session(sessions)
    monkeypatch.setattr(deps, "begin_activity", broken)
    response = await create(panel, headers)
    assert (response.status_code, response.json()["code"]) == (503, "SERVICE_UNAVAILABLE")
    async with sessions() as session:
        assert (await session.execute(select(Tenant))).all() == []


async def test_the_entry_exists_before_the_action(panel, sessions, monkeypatch) -> None:
    """What a process that dies leaves behind."""
    _, headers = await open_session(sessions)
    seen = []

    async def interrupted(*_args) -> None:
        seen.extend(await entries(sessions))
        raise RuntimeError("boom")

    monkeypatch.setattr(admin_tenants, "create_tenant", interrupted)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as browser:
        response = await create(browser, headers)
    assert response.status_code == 500
    assert [(entry.action, entry.outcome) for entry in seen] == [("createTenant", None)]
    [entry] = await entries(sessions)
    assert (entry.outcome, entry.error_code) == (ActivityOutcome.FAILED, "INTERNAL_ERROR")


async def test_a_result_that_cannot_be_stored_does_not_hide_the_action(
    panel, sessions, monkeypatch
) -> None:
    async def broken(*_args, **_kwargs) -> None:
        raise ConnectionError

    _, headers = await open_session(sessions)
    monkeypatch.setattr("admin_api.api.activity.finish_activity", broken)
    assert (await create(panel, headers)).status_code == 201
    [entry] = await entries(sessions)
    assert entry.outcome is None
