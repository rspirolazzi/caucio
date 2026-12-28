from __future__ import annotations

import uuid

import pytest

from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.protocols import IntegrationError
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant


async def rename(client, tenant_id, name="Pizzería Norte", expected="Cliente Demo", **extra):
    return await client.patch(
        f"/admin/tenants/{tenant_id}",
        headers=ADMIN_HEADERS,
        json={"name": name, "expected_name": expected, **extra},
    )


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(db_session, client, fake_stack, settings)


def name_in_medusa(stack) -> str | None:
    return stack.state.merchant_names.get("medusa-backend-cliente-demo")


async def test_the_name_changes_and_the_identifier_does_not(
    client, tenant, fake_stack, enqueue_calls
) -> None:
    routes = dict(fake_stack.state.traefik_routes)
    enqueue_calls.clear()
    response = await rename(client, tenant.id, "  Pizzería Norte ")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "tenant_id": str(tenant.id), "name": "Pizzería Norte", "slug": "cliente-demo",
    }
    assert name_in_medusa(fake_stack) == "Pizzería Norte"
    detail = (await client.get(f"/admin/tenants/{tenant.id}", headers=ADMIN_HEADERS)).json()
    assert (detail["name"], detail["slug"], detail["status"]) == (
        "Pizzería Norte", "cliente-demo", "active",
    )
    listed = await client.get("/admin/tenants?search=norte", headers=ADMIN_HEADERS)
    assert [item["name"] for item in listed.json()["items"]] == ["Pizzería Norte"]
    # The orders keep coming in as before.
    assert fake_stack.state.traefik_routes == routes and enqueue_calls == []


async def test_a_name_that_somebody_else_changed(client, tenant, fake_stack) -> None:
    assert (await rename(client, tenant.id, "Uno")).status_code == 200
    response = await rename(client, tenant.id, "Dos")
    assert (response.status_code, response.json()["code"]) == (409, "STALE_DATA")
    assert name_in_medusa(fake_stack) == "Uno"
    # Without the first answer, the same request can be sent again.
    assert (await rename(client, tenant.id, "Uno")).status_code == 200
    assert (await rename(client, tenant.id, "Dos", expected="Uno")).status_code == 200


@pytest.mark.parametrize(
    ("status", "accepted"),
    [
        (TenantStatus.SUSPENDED, True),
        (TenantStatus.SUSPENDING, True),
        (TenantStatus.PROVISIONING_FAILED, False),
    ],
)
async def test_the_status_of_the_tenant(
    client, tenant, db_session, fake_stack, status, accepted
) -> None:
    tenant.status = status
    await db_session.commit()
    response = await rename(client, tenant.id)
    if accepted:
        assert response.status_code == 200, response.text
        assert name_in_medusa(fake_stack) == "Pizzería Norte"
    else:
        assert (response.status_code, response.json()["code"]) == (409, "INVALID_TENANT_STATUS")
        assert name_in_medusa(fake_stack) is None


async def test_before_the_provisioning_ends(client, db_session) -> None:
    tenant = (await intake_tenant(db_session)).tenant
    response = await rename(client, tenant.id)
    assert (response.status_code, response.json()["code"]) == (409, "INVALID_TENANT_STATUS")


@pytest.mark.parametrize(
    ("cause", "status", "code"),
    [
        ("MEDUSA_UNAVAILABLE", 503, "TENANT_INSTANCE_UNAVAILABLE"),
        ("MEDUSA_OUTDATED", 409, "TENANT_INSTANCE_OUTDATED"),
    ],
)
async def test_when_medusa_fails_the_platform_keeps_the_name(
    client, tenant, db_session, fake_stack, monkeypatch, cause, status, code
) -> None:
    async def fail(*_args, **_options):
        raise IntegrationError(cause, "internal address")

    with monkeypatch.context() as patch:
        patch.setattr(fake_stack.medusa, "set_merchant_name", fail)
        response = await rename(client, tenant.id)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert "internal address" not in response.text
    await db_session.refresh(tenant)
    assert tenant.name == "Cliente Demo"
    assert (await rename(client, tenant.id)).status_code == 200


async def test_going_back_after_a_change_that_only_reached_medusa(
    client, tenant, fake_stack
) -> None:
    fake_stack.state.merchant_names["medusa-backend-cliente-demo"] = "A medias"
    assert (await rename(client, tenant.id, "Cliente Demo")).status_code == 200
    assert name_in_medusa(fake_stack) == "Cliente Demo"


async def test_what_is_not_accepted(client, tenant) -> None:
    for name in ("", "   ", "x" * 256):
        assert (await rename(client, tenant.id, name)).status_code == 422
    assert (await rename(client, tenant.id, slug="otro")).status_code == 422
    response = await rename(client, uuid.uuid4())
    assert (response.status_code, response.json()["code"]) == (404, "TENANT_NOT_FOUND")
