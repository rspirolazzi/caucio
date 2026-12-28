from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from admin_api.domain.activity import (
    ActivityOutcome,
    ActivityReference,
    ActivityTarget,
    OperatorActivity,
)
from admin_api.domain.channel_changes import ChannelChange, ChannelChangeStatus
from admin_api.domain.operators import OperatorRole
from admin_api.domain.provisioning import AttemptStatus, CleanupStatus
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant, request_channel
from tests.operator_helpers import open_session

NOON = datetime(2026, 1, 10, 12, tzinfo=UTC)


def _entry(**changes) -> OperatorActivity:
    values = {
        "actor": "ana@example.com",
        "action": "suspendTenant",
        "outcome": ActivityOutcome.SUCCEEDED,
        "occurred_at": NOON,
        "correlation_id": "ref-1",
    }
    return OperatorActivity(**{**values, **changes})


@pytest.fixture
def store(db_session):
    async def add(*entries: OperatorActivity) -> list[str]:
        db_session.add_all(entries)
        await db_session.commit()
        return [str(entry.id) for entry in entries]

    return add


@pytest.fixture
def read(client):
    async def get(**query) -> dict:
        response = await client.get("/admin/activity", params=query, headers=ADMIN_HEADERS)
        assert response.status_code == 200, response.text
        return response.json()

    return get


def _ids(page: dict) -> list[str]:
    return [item["id"] for item in page["items"]]


async def test_who_what_when_and_how_it_ended(client, session_factory, db_session, fake_stack) -> None:
    tenant = (await intake_tenant(db_session, stack=fake_stack)).tenant
    _, headers = await open_session(session_factory)
    _, reader = await open_session(session_factory, role=OperatorRole.READ)
    email = (await client.get("/auth/session", headers=headers)).json()["operator"]["email"]
    rejected = await client.post(
        f"/admin/tenants/{tenant.id}/suspend",
        json={"reason": "Private reason"},
        headers={**headers, "X-Correlation-ID": "ref-9"},
    )
    assert rejected.status_code == 409

    response = await client.get("/admin/activity", headers=reader)
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert item == {
        "id": item["id"], "occurred_at": item["occurred_at"], "actor": email,
        "action": "suspendTenant", "tenant_id": str(tenant.id), "tenant_name": tenant.name,
        "target_type": None, "target_id": None, "outcome": "rejected", "operation_status": None,
        "error_code": "INVALID_TENANT_STATUS", "correlation_id": "ref-9",
    }
    assert datetime.fromisoformat(item["occurred_at"]).tzinfo is not None
    assert "Private reason" not in response.text


async def test_filters(db_session, fake_stack, store, read) -> None:
    tenant = (await intake_tenant(db_session, stack=fake_stack)).tenant
    old, own, server, unknown, new = await store(
        _entry(occurred_at=NOON - timedelta(days=1)),
        _entry(tenant_id=tenant.id),
        _entry(actor="server", action="createOperator", occurred_at=NOON + timedelta(seconds=1)),
        _entry(actor=None, action="login", occurred_at=NOON + timedelta(seconds=2)),
        _entry(occurred_at=NOON + timedelta(days=1), tenant_id=tenant.id),
    )
    for query, expected in (
        ({}, [new, unknown, server, own, old]),
        ({"tenant_id": str(tenant.id)}, [new, own]),
        ({"tenant_id": str(uuid.uuid4())}, []),
        ({"actor": " Ana@example.com "}, [new, own, old]),
        ({"actor": "server"}, [server]),
        ({"actor": "ana"}, []),
        ({"from": NOON.isoformat()}, [new, unknown, server, own]),
        # Without the end, so that one day does not repeat the start of the next one.
        ({"to": NOON.isoformat()}, [old]),
        ({"from": "2026-01-10T09:00:00-03:00", "to": "2026-01-10T12:00:01"}, [own]),
        (
            {"tenant_id": str(tenant.id), "actor": "ana@example.com", "to": "2026-01-11T00:00:00Z"},
            [own],
        ),
    ):
        assert _ids(await read(**query)) == expected, query


@pytest.mark.parametrize(
    "query",
    [
        {"cursor": "other"},
        {"cursor": str(uuid.uuid4())},
        {"tenant_id": "other"},
        {"from": "yesterday"},
        {"from": "2026-01-02T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
        {"from": "0001-01-01T00:00:00+14:00"},
        {"actor": "a\x00"},
        {"actor": "a" * 256},
        {"limit": 0},
        {"limit": 201},
    ],
)
async def test_invalid_filters(client, query) -> None:
    response = await client.get("/admin/activity", params=query, headers=ADMIN_HEADERS)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


async def test_new_actions_do_not_move_the_pages(store, read) -> None:
    # All at the same instant: only the id tells them apart.
    stored = await store(*[_entry() for _ in range(5)])
    seen: list[str] = []
    page = await read(limit=2)
    while True:
        assert len(page["items"]) <= 2
        seen += _ids(page)
        if page["next_cursor"] is None:
            break
        await store(_entry(occurred_at=NOON + timedelta(hours=len(seen))))
        page = await read(limit=2, cursor=page["next_cursor"])
    assert seen == sorted(stored, reverse=True)


async def test_the_operation_as_it_is_now(client, db_session, fake_stack, settings, read) -> None:
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=["rappi"]
    )
    change = await request_channel(client, tenant, "add", "glovo")
    for status in ChannelChangeStatus:
        row = await db_session.get(ChannelChange, uuid.UUID(change["id"]), populate_existing=True)
        row.status = status
        await db_session.commit()
        item = (await read())["items"][0]
        assert (item["action"], item["outcome"], item["operation_status"]) == (
            "addChannel", "accepted", status.value,
        )
        assert (item["target_type"], item["target_id"]) == ("channel", "glovo")


async def test_a_new_tenant_and_the_retry_of_its_cleanup(
    db_session, fake_stack, store, read
) -> None:
    attempt = (await intake_tenant(db_session, stack=fake_stack)).attempt
    attempt.status, attempt.cleanup_status = AttemptStatus.FAILED, CleanupStatus.SUCCEEDED
    reference = {
        "tenant_id": attempt.tenant_id,
        "reference_type": ActivityReference.PROVISIONING_ATTEMPT,
        "reference_id": attempt.id,
    }
    await store(
        # It answers 201, and the work goes on.
        _entry(action="createTenant", **reference),
        _entry(
            action="retryProvisioningCleanup",
            outcome=ActivityOutcome.ACCEPTED,
            occurred_at=NOON - timedelta(1),
            **reference,
        ),
        _entry(
            action="retryProvisioning",
            outcome=ActivityOutcome.FAILED,
            occurred_at=NOON - timedelta(2),
            **reference,
        ),
        _entry(
            outcome=ActivityOutcome.ACCEPTED,
            occurred_at=NOON - timedelta(3),
            reference_type=ActivityReference.LICENSE_OPERATION,
            reference_id=uuid.uuid4(),
        ),
    )
    assert [item["operation_status"] for item in (await read())["items"]] == [
        "failed", "succeeded", None, None,
    ]


async def test_an_action_without_a_confirmed_result(store, read) -> None:
    await store(
        _entry(outcome=None, target_type=ActivityTarget.OPERATOR, target_id="operator-1")
    )
    [item] = (await read())["items"]
    assert (item["outcome"], item["operation_status"], item["error_code"]) == (None, None, None)
    assert (item["target_type"], item["target_id"]) == ("operator", "operator-1")
