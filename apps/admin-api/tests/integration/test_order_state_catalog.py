from __future__ import annotations

import time

import pytest

from tests.helpers import ADMIN_HEADERS, intake_tenant, run_attempt

CHANNELS = [
    "rappi",
    "pedidosya",
    "mercado_libre",
    "glovo",
    "uber_eats",
    "cabify",
]


@pytest.mark.asyncio
async def test_five_tenants_six_channels_catalog_within_five_seconds(
    client, db_session, fake_stack, settings
) -> None:
    fake_stack.state.plans["starter"] = len(CHANNELS)
    for index in range(5):
        result = await intake_tenant(
            db_session,
            stack=fake_stack,
            name=f"Cliente Catálogo {index}",
            channels=CHANNELS,
            order_states=[
                {
                    "code": "PREPARADO",
                    "label": "Preparado",
                    "action": "add",
                    "after": "IN_PREPARATION",
                }
            ],
        )
        await run_attempt(
            db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
        )
        started = time.perf_counter()
        response = await client.get(
            f"/admin/tenants/{result.tenant.id}/order-states",
            headers=ADMIN_HEADERS,
        )
        elapsed = time.perf_counter() - started
        assert response.status_code == 200
        assert response.json()["version"] == 2
        assert elapsed < 5.0


@pytest.mark.asyncio
async def test_catalogs_are_isolated_per_tenant(
    client, db_session, fake_stack, settings
) -> None:
    first = await intake_tenant(
        db_session,
        name="Cliente A Catálogo",
        order_states=[
            {"code": "PREPARADO", "label": "Preparado", "action": "add", "after": "IN_PREPARATION"}
        ],
    )
    second = await intake_tenant(
        db_session,
        name="Cliente B Catálogo",
        order_states=[
            {"code": "LISTO", "label": "Listo", "action": "replace", "replaces_code": "READY"}
        ],
    )
    for result in (first, second):
        await run_attempt(
            db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
        )

    first_catalog = await client.get(
        f"/admin/tenants/{first.tenant.id}/order-states", headers=ADMIN_HEADERS
    )
    second_catalog = await client.get(
        f"/admin/tenants/{second.tenant.id}/order-states", headers=ADMIN_HEADERS
    )
    assert first_catalog.status_code == second_catalog.status_code == 200
    first_codes = {state["code"] for state in first_catalog.json()["states"]}
    second_codes = {state["code"] for state in second_catalog.json()["states"]}
    assert "PREPARADO" in first_codes and "LISTO" not in first_codes
    assert "LISTO" in second_codes and "PREPARADO" not in second_codes
