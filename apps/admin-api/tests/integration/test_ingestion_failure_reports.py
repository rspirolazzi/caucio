"""The periodic task against the platform database and the fakes of Convoy and Medusa."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from admin_api.domain.channels import Channel
from admin_api.domain.notifications import NotificationTenant
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.ingestion.source_config import get_source_config
from admin_api.services.notifications.ingestion_failures import report_ingestion_failures
from admin_api.workers.celery_app import celery_app
from tests.helpers import intake_tenant, run_attempt

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


async def _failing_tenant(session, stack, settings, name: str) -> str:
    result = await intake_tenant(session, name=name, channels=["rappi"])
    await run_attempt(session, attempt_id=result.attempt.id, stack=stack, settings=settings)
    config = await get_source_config(session, result.tenant.id, Channel.RAPPI)
    project = stack.state.convoy
    project["event_deliveries"] += [
        {"id": f"d{number}", "status": status, "source_id": config.source_id, "endpoint_id": config.endpoint_id,
         "created_at": "2026-01-01T11:00:00Z", "updated_at": "2026-01-01T11:30:00Z"}
        for number, status in enumerate(["Failure", "Failure", "Success"])
    ]
    return str(result.tenant.id)


async def test_each_tenant_gets_its_own_failures(db_session, fake_stack, settings) -> None:
    one = await _failing_tenant(db_session, fake_stack, settings, "Tienda Uno")
    two = await _failing_tenant(db_session, fake_stack, settings, "Tienda Dos")
    failure = {
        "channel": "rappi", "reason": "DELIVERY_EXHAUSTED", "count": 2,
        "window_start": "2026-01-01T11:00:00+00:00",
    }
    summary = await report_ingestion_failures(db_session, stack=fake_stack, now=NOW)
    assert summary == {"reported": 2, "failed": 0}
    assert fake_stack.state.medusa_ingestion_failures == {one: [failure], two: [failure]}

    # A tenant that does not answer does not stop the next one, and a suspended one is skipped.
    report = fake_stack.medusa.report_ingestion_failure
    asked = []

    async def first_fails(instance_ref, payload, **kwargs):
        asked.append(instance_ref.external_id)
        if len(asked) == 1:
            raise IntegrationError("MEDUSA_UNAVAILABLE", "x", transient=True)
        await report(instance_ref, payload, **kwargs)

    fake_stack.medusa.report_ingestion_failure = first_fails
    summary = await report_ingestion_failures(db_session, stack=fake_stack, now=NOW)
    assert summary == {"reported": 1, "failed": 1}
    for registration in (await db_session.execute(select(NotificationTenant))).scalars():
        registration.suspended_at = NOW
    await db_session.flush()
    summary = await report_ingestion_failures(db_session, stack=fake_stack, now=NOW)
    assert summary == {"reported": 0, "failed": 0}


def test_the_task_runs_every_minute() -> None:
    entry = celery_app.conf.beat_schedule["report-ingestion-failures"]
    assert entry["schedule"] == 60.0
    celery_app.loader.import_default_modules()
    assert entry["task"] in celery_app.tasks
    assert entry["task"] in celery_app.conf.task_routes
