from __future__ import annotations

import pytest

from admin_api.domain.channels import Channel
from admin_api.services.ingestion.reconciliation import reconcile_tenant_ingestion
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import intake_tenant, run_attempt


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
