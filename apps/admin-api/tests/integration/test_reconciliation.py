from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.api.deps import get_session
from admin_api.domain.channels import Channel
from admin_api.domain.licensing import LicenseAction, LicenseOperation, LicenseOperationStatus
from admin_api.domain.tenant import TenantStatus
from admin_api.main import app
from admin_api.services.ingestion.reconciliation import (
    reconcile_active_tenants,
    reconcile_tenant_ingestion,
    sync_tenant_routes,
)
from admin_api.services.ingestion.source_config import get_source_config
from admin_api.services.licensing.locks import tenant_lock
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    intake_tenant,
    run_attempt,
    run_license_operation,
)
from tests.platform_db import alembic, platform_url


@pytest.mark.asyncio
async def test_reconciliation_backfills_source_config_idempotently(
    db_session, settings, fake_stack
) -> None:
    result = await intake_tenant(db_session, channels=["rappi"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=fake_stack,
        settings=settings,
    )
    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None
    await db_session.delete(config)
    await db_session.commit()
    assert await get_source_config(db_session, result.tenant.id, Channel.RAPPI) is None

    first = await reconcile_tenant_ingestion(
        db_session,
        tenant_id=result.tenant.id,
        stack=fake_stack,
        settings=settings,
    )
    assert first["channels"] == 1
    restored = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert restored is not None
    assert restored.channel == Channel.RAPPI
    assert restored.status.value == "pending_credentials"

    second = await reconcile_tenant_ingestion(
        db_session,
        tenant_id=result.tenant.id,
        stack=fake_stack,
        settings=settings,
    )
    assert second["channels"] == 1
    again = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert again is not None
    assert again.source_id == restored.source_id
    assert again.endpoint_id == restored.endpoint_id
    assert again.n8n_workflow_id == restored.n8n_workflow_id


UNFINISHED = {
    "suspending": "suspend",
    "reactivating": "reactivate",
}


async def _set_status(session, tenant, status: str) -> None:
    tenant.status = TenantStatus(status)
    if status in UNFINISHED:
        session.add(LicenseOperation(
            tenant_id=tenant.id, action=LicenseAction(UNFINISHED[status]),
            status=LicenseOperationStatus.RUNNING, reason="Impago",
            requested_by="operator", last_requested_by="operator",
        ))
    await session.commit()


async def _reconcile(session, tenant, stack, settings) -> None:
    await sync_tenant_routes(session, tenant_id=tenant.id, stack=stack)
    await reconcile_tenant_ingestion(
        session, tenant_id=tenant.id, stack=stack, settings=settings
    )
    await reconcile_active_tenants(session, stack=stack, settings=settings)


@pytest.mark.parametrize("status", ["suspending", "suspended", "reactivating"])
async def test_nothing_is_published_or_activated_without_service(
    client, db_session, settings, fake_stack, monkeypatch, status
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    fake_stack.state.traefik_routes.clear()
    fake_stack.state.tracking_routes.clear()
    monkeypatch.setattr(fake_stack.n8n, "ensure_workflow", None)
    await _set_status(db_session, tenant, status)
    await _reconcile(db_session, tenant, fake_stack, settings)
    assert fake_stack.state.traefik_routes == {} and fake_stack.state.tracking_routes == {}


async def test_the_routes_of_an_unfinished_reactivation_are_kept(
    client, db_session, settings, fake_stack
) -> None:
    # Its step is already done and would not run again.
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    await _set_status(db_session, tenant, "reactivating")
    await _reconcile(db_session, tenant, fake_stack, settings)
    assert fake_stack.state.traefik_routes and fake_stack.state.tracking_routes


@pytest.mark.parametrize("status", UNFINISHED)
async def test_a_channel_cannot_change_during_an_operation(
    client, db_session, settings, fake_stack, status
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    await _set_status(db_session, tenant, status)
    base = f"/admin/tenants/{tenant.id}/channels/rappi/source-config"
    for response in (
        await client.put(base, headers=ADMIN_HEADERS, json={"hmac_secret": "another"}),
        await client.post(f"{base}/disable", headers=ADMIN_HEADERS),
        await client.post(f"{base}/enable", headers=ADMIN_HEADERS),
    ):
        assert response.status_code == 409
        assert response.json()["code"] == "LICENSE_OPERATION_IN_PROGRESS"
    # Once suspended, it can be prepared for the reactivation.
    tenant.status = TenantStatus.SUSPENDED
    await db_session.commit()
    response = await client.post(f"{base}/disable", headers=ADMIN_HEADERS)
    assert response.status_code == 200


@pytest.mark.integration
async def test_a_suspension_accepted_while_it_waits_for_the_lock(
    postgres_container, client, settings, fake_stack
) -> None:
    alembic(postgres_container, "upgrade", "head")
    pg_engine = create_async_engine(platform_url(postgres_container))
    factory = async_sessionmaker(pg_engine, expire_on_commit=False)

    async def pg_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = pg_session
    try:
        async with factory() as session:
            tenant = await active_tenant(session, client, fake_stack, settings)
        async with factory() as session, factory() as other:
            async with tenant_lock(pg_engine, tenant.id):
                waiting = [
                    asyncio.create_task(
                        sync_tenant_routes(session, tenant_id=tenant.id, stack=fake_stack)
                    ),
                    asyncio.create_task(
                        reconcile_tenant_ingestion(
                            other, tenant_id=tenant.id, stack=fake_stack, settings=settings
                        )
                    ),
                ]
                await asyncio.sleep(0.5)
                assert not any(task.done() for task in waiting)
                # The acceptance does not need the lock.
                accepted = await asyncio.wait_for(
                    client.post(
                        f"/admin/tenants/{tenant.id}/suspend",
                        headers=ADMIN_HEADERS, json={"reason": "Impago"},
                    ), 5,
                )
                assert accepted.status_code == 202, accepted.text
                fake_stack.state.traefik_routes.clear()
            await asyncio.wait_for(asyncio.gather(*waiting), 10)
        assert fake_stack.state.traefik_routes == {}
        # Twice at once, like a repeated message: only one does the work.
        operation_id = accepted.json()["operation_id"]
        await asyncio.gather(
            *(run_license_operation(pg_engine, operation_id, fake_stack) for _ in range(2))
        )
        async with factory() as session:
            operation = await session.get(LicenseOperation, uuid.UUID(operation_id))
            assert operation.status == LicenseOperationStatus.SUCCEEDED
            assert {step.attempts for step in operation.steps} == {1}
    finally:
        await pg_engine.dispose()
