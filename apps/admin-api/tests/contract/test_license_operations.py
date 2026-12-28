from __future__ import annotations

import uuid

import pytest

from admin_api.api.deps import get_operator
from admin_api.api.v1 import admin_licenses
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.licensing import LicenseOperation, LicenseOperationStatus
from admin_api.domain.operators import OperatorRole
from admin_api.main import app
from tests.contract.test_license_suspend import assert_schema, audit, suspend
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant, run_license_operation


def with_zone(item: dict, *fields: str) -> dict:
    """SQLite loses the time zone that PostgreSQL returns."""
    return {**item, **{field: f"{item[field]}Z" for field in fields}}


async def retry(client, tenant_id, operation_id):
    return await client.post(
        f"/admin/tenants/{tenant_id}/license-operations/{operation_id}/retry",
        headers=ADMIN_HEADERS,
    )


async def history(client, tenant_id, **params):
    return await client.get(
        f"/admin/tenants/{tenant_id}/license-audit", headers=ADMIN_HEADERS, params=params
    )


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(db_session, client, fake_stack, settings)


@pytest.fixture
async def incomplete(client, tenant, fake_stack, engine, enqueue_calls) -> str:
    """A suspension whose n8n step failed. The service answers again."""
    operation_id = (await suspend(client, tenant.id)).json()["operation_id"]
    fake_stack.state.failures.add("n8n_deactivate")
    await run_license_operation(engine, operation_id, fake_stack)
    fake_stack.state.failures.clear()
    enqueue_calls.clear()
    return operation_id


async def test_retry_is_accepted_once(
    client, tenant, incomplete, db_session, enqueue_calls
) -> None:
    app.dependency_overrides[get_operator] = lambda: OperatorPrincipal(
        "second-operator", OperatorRole.ADMIN
    )
    response = await retry(client, tenant.id, incomplete)
    assert response.status_code == 202, response.text
    body = response.json()
    steps = [with_zone(step, "finished_at") for step in body["steps"]]
    assert_schema("Operation", {**with_zone(body, "created_at"), "steps": steps})
    assert (body["operation_id"], body["status"]) == (incomplete, "queued")
    assert body["requested_by"] == "dev-operator"
    assert response.headers["Location"].endswith(f"/license-operations/{incomplete}")
    assert enqueue_calls == [("license", incomplete)]
    operation = await db_session.get(LicenseOperation, uuid.UUID(incomplete))
    assert operation.last_requested_by == "second-operator"

    again = await retry(client, tenant.id, incomplete)
    assert (again.status_code, again.json()["code"]) == (409, "LICENSE_OPERATION_IN_PROGRESS")
    assert_schema("Problem", again.json())
    assert len(enqueue_calls) == 1
    requested, rejected = (await audit(db_session, tenant.id))[-2:]
    assert [(item.outcome.value, item.actor, item.reason) for item in (requested, rejected)] == [
        ("requested", "second-operator", "Factura impaga"),
        ("rejected", "second-operator", "Factura impaga"),
    ]
    assert str(rejected.operation_id) == incomplete
    assert rejected.details == {"error_code": "LICENSE_OPERATION_IN_PROGRESS"}


async def test_a_running_or_finished_operation_is_not_retried(
    client, tenant, incomplete, db_session, enqueue_calls
) -> None:
    operation = await db_session.get(LicenseOperation, uuid.UUID(incomplete))
    for status, code in (
        ("running", "LICENSE_OPERATION_IN_PROGRESS"),
        ("succeeded", "LICENSE_OPERATION_NOT_RETRYABLE"),
    ):
        operation.status = LicenseOperationStatus(status)
        await db_session.commit()
        response = await retry(client, tenant.id, incomplete)
        assert (response.status_code, response.json()["code"]) == (409, code)
        await db_session.refresh(operation)
        assert operation.status.value == status
    assert enqueue_calls == []


async def test_retry_of_something_that_does_not_exist(
    client, tenant, incomplete, db_session
) -> None:
    other = (await intake_tenant(db_session, name="Otro")).tenant
    for tenant_id, operation_id, code in (
        (uuid.uuid4(), incomplete, "TENANT_NOT_FOUND"),
        (tenant.id, uuid.uuid4(), "LICENSE_OPERATION_NOT_FOUND"),
        (other.id, incomplete, "LICENSE_OPERATION_NOT_FOUND"),
    ):
        response = await retry(client, tenant_id, operation_id)
        assert (response.status_code, response.json()["code"]) == (404, code)


async def test_retry_with_the_queue_down(
    client, tenant, incomplete, db_session, monkeypatch
) -> None:
    def fail(_operation_id) -> None:
        raise ConnectionError

    monkeypatch.setattr(admin_licenses, "enqueue_license_operation", fail)
    assert (await retry(client, tenant.id, incomplete)).status_code == 503
    # It stays accepted; the periodic task sends it.
    operation = await db_session.get(LicenseOperation, uuid.UUID(incomplete))
    assert operation.status == LicenseOperationStatus.QUEUED


async def test_a_reader_sees_the_history_and_cannot_retry(client, tenant, incomplete) -> None:
    app.dependency_overrides[get_operator] = lambda: OperatorPrincipal("support", OperatorRole.READ)
    assert (await retry(client, tenant.id, incomplete)).status_code == 403
    assert (await history(client, tenant.id)).status_code == 200


async def test_history_from_newest_to_oldest(
    client, tenant, incomplete, engine, fake_stack
) -> None:
    await retry(client, tenant.id, incomplete)
    await run_license_operation(engine, incomplete, fake_stack)
    await client.put(
        f"/admin/tenants/{tenant.id}/plan", headers=ADMIN_HEADERS, json={"plan_code": "pro"}
    )
    response = await history(client, tenant.id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["next_cursor"] is None
    for item in body["items"]:
        assert_schema("AuditEntry", with_zone(item, "occurred_at"))
    assert [(item["action"], item["outcome"], item["details"]) for item in body["items"]] == [
        ("change_plan", "succeeded", {"from_plan": "starter", "to_plan": "pro"}),
        ("suspend", "succeeded", {}),
        ("suspend", "requested", {}),
        ("suspend", "incomplete", {"failed_steps": ["n8n_workflows"]}),
        ("suspend", "requested", {}),
        ("issue", "succeeded", {"to_plan": "starter"}),
    ]
    assert body["items"][1]["actor"] == "dev-operator"
    assert body["items"][1]["reason"] == "Factura impaga"


async def test_history_in_pages(client, tenant, incomplete, db_session) -> None:
    everything = (await history(client, tenant.id)).json()["items"]
    assert len(everything) == 3
    first = (await history(client, tenant.id, limit=2)).json()
    # A new entry does not move the following page.
    await retry(client, tenant.id, incomplete)
    second = (await history(client, tenant.id, limit=2, cursor=first["next_cursor"])).json()
    assert first["items"] + second["items"] == everything and second["next_cursor"] is None

    # Entries of the same instant are neither repeated nor lost.
    for entry in await audit(db_session, tenant.id, issuing=True):
        entry.occurred_at = entry.occurred_at.replace(year=2026, month=1, day=1, hour=0, minute=0,
                                                      second=0, microsecond=0)
    await db_session.commit()
    seen, cursor = [], None
    for _ in range(4):
        page = (await history(client, tenant.id, limit=1, **({"cursor": cursor} if cursor else {}))
                ).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
    assert len(set(seen)) == 4 and cursor is None


async def test_history_with_invalid_parameters(client, tenant, incomplete, db_session) -> None:
    other = (await intake_tenant(db_session, name="Otro")).tenant
    foreign = (await history(client, tenant.id)).json()["items"][0]["id"]
    assert (await history(client, other.id)).json() == {"items": [], "next_cursor": None}
    for tenant_id, params in (
        (tenant.id, {"limit": 0}), (tenant.id, {"limit": 201}), (tenant.id, {"cursor": "x"}),
        (tenant.id, {"cursor": str(uuid.uuid4())}), (other.id, {"cursor": foreign}),
    ):
        response = await history(client, tenant_id, **params)
        assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")
    missing = await history(client, uuid.uuid4())
    assert (missing.status_code, missing.json()["code"]) == (404, "TENANT_NOT_FOUND")


async def test_no_secrets_nor_texts_of_the_services(
    client, tenant, fake_stack, engine, monkeypatch
) -> None:
    async def fail(*_args, **_kwargs):
        raise RuntimeError("text of the service with KG-SECRET")

    monkeypatch.setattr(fake_stack.keygate, "suspend_license", fail)
    operation_id = (await suspend(client, tenant.id)).json()["operation_id"]
    await run_license_operation(engine, operation_id, fake_stack)
    texts = [
        (await history(client, tenant.id)).text,
        (await retry(client, tenant.id, operation_id)).text,
        (await client.get(f"/admin/tenants/{tenant.id}/license", headers=ADMIN_HEADERS)).text,
    ]
    secrets = [item["license_key"] for item in fake_stack.state.licenses.values()]
    assert secrets and "UNEXPECTED_ERROR" in texts[1]
    for text in texts:
        assert not any(secret in text for secret in [*secrets, "KG-SECRET", "text of the service"])
