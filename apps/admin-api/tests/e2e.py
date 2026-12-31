"""The API that the browser tests of the admin panel use, with fake integrations and SQLite.

    python tests/e2e.py serve <port>
    python tests/e2e.py account <admin|read> <new|configured>

Playwright sets the configuration in the environment: see `apps/admin-panel/playwright.config.ts`.
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from admin_api.db import models  # noqa: E402,F401
from admin_api.db.base import Base  # noqa: E402
from admin_api.db.session import get_engine, get_sessionmaker  # noqa: E402
from admin_api.domain.operators import OperatorRole  # noqa: E402
from tests.channel_fakes import FakeChannels  # noqa: E402
from tests.operator_helpers import create_account  # noqa: E402


async def _create_tables() -> None:
    async with get_engine().begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    await get_engine().dispose()


async def _account(role: str, state: str) -> None:
    account = await create_account(
        get_sessionmaker(), role=OperatorRole(role), configured=state == "configured"
    )
    print(json.dumps(vars(account), default=str))
    await get_engine().dispose()


def _run_tasks_here() -> None:
    """There is no worker nor queue: what they would do runs in the server itself."""
    from admin_api.api.v1 import admin_channels, admin_licenses, admin_tenants, admin_webhooks
    from admin_api.core.config import get_settings
    from admin_api.domain.licensing import LicenseStep
    from admin_api.domain.provisioning import ProvisioningAttempt
    from admin_api.domain.tenant import Tenant
    from admin_api.integrations.factory import build_integration_stack
    from admin_api.integrations.protocols import IntegrationError
    from admin_api.services.channels import runner as channel_runner
    from admin_api.services.connections.credentials import get_connection
    from admin_api.services.licensing import runner
    from admin_api.services.licensing.resources import source_configs
    from admin_api.services.provisioning import orchestrator
    from admin_api.workers import channel_tasks, license_tasks
    from admin_api.workers import provisioning_tasks as work

    dispatch_step = orchestrator._dispatch_step
    already_failed: set[object] = set()

    async def dispatch(session, *, tenant, step_key, **options) -> None:
        """The name of the tenant chooses: some are slow, and some fail the first time."""
        if "lento" in tenant.name:
            await asyncio.sleep(0.25)
        if "falla" in tenant.name and step_key == "tenant_database":
            if tenant.id not in already_failed:
                already_failed.add(tenant.id)
                raise IntegrationError("POSTGRES_ADMIN_UNAVAILABLE", "internal text")
        await dispatch_step(session, tenant=tenant, step_key=step_key, **options)

    orchestrator._dispatch_step = dispatch

    def as_named(step, action):
        """The same for the steps of a suspension and of a reactivation."""

        async def run(stack, services) -> None:
            if "lento" in services.slug:
                await asyncio.sleep(0.6)
            if "incompleto" in services.slug and step == LicenseStep.N8N_WORKFLOWS:
                if (services.slug, action) not in already_failed:
                    already_failed.add((services.slug, action))
                    raise IntegrationError("N8N_UNAVAILABLE", "internal text")
            await action(stack, services)

        return run

    for actions in (runner._SUSPEND, runner._REACTIVATE):
        actions.update({step: as_named(step, action) for step, action in actions.items()})

    def change_as_named(action):
        """The same for the channels. Removing fails after the route is withdrawn."""

        async def run(session, *, tenant, channel, begin, **options) -> None:
            if "lento" in tenant.slug:
                await asyncio.sleep(1.5)

            def begin_or_fail(step) -> None:
                begin(step)
                if "incompleto" in tenant.slug and step == channel_runner.ChannelStep.CONVOY_OBJECTS:
                    if (tenant.slug, channel, action) not in already_failed:
                        already_failed.add((tenant.slug, channel, action))
                        raise IntegrationError("CONVOY_UNAVAILABLE", "internal text")

            await action(session, tenant=tenant, channel=channel, begin=begin_or_fail, **options)
            connection = await get_connection(session, tenant.id, channel)
            if "vencido" in tenant.slug and connection and connection.environment == "production":
                # What was accepted to connect stops working.
                channels.rejected.add("expires")

        return run

    channels = FakeChannels().install(SimpleNamespace(setattr=setattr))
    channel_runner._ACTIONS.update(
        {name: change_as_named(action) for name, action in channel_runner._ACTIONS.items()}
    )
    running: set[asyncio.Task] = set()
    one_at_a_time = asyncio.Lock()

    async def attempt(job, attempt_id: str) -> None:
        async with one_at_a_time:
            for retries_left in (3, 2, 1, 0):
                try:
                    return await job(attempt_id)
                except Exception as exc:  # noqa: BLE001
                    # As the worker does. SQLite refuses a write while a request makes another.
                    print(f"e2e task failed ({retries_left} retries left): {exc!r}", file=sys.stderr)
                    await asyncio.sleep(0.2)

    def start(job, attempt_id: object) -> None:
        task = asyncio.get_running_loop().create_task(attempt(job, str(attempt_id)))
        running.add(task)
        task.add_done_callback(running.discard)

    async def receive_orders(attempt_id: str) -> None:
        """A tenant named "pedidos" has already received some on each channel."""
        async with get_sessionmaker()() as session:
            attempt = await session.get(ProvisioningAttempt, uuid.UUID(attempt_id))
            tenant = await session.get(Tenant, attempt.tenant_id)
            configs = await source_configs(session, tenant.id) if "pedidos" in tenant.name else []
        state = build_integration_stack(get_settings()).state
        now = datetime.now(UTC)
        results = ["Success"] * 53 + ["Failure", "Discarded", "Retry"]
        for config in configs:
            channel = config.channel.value
            for name in state.containers:
                if tenant.slug in name:
                    state.open_channel_orders[(name, channel)] = 2
            for number, status in enumerate(results):
                # The last one is of three days ago.
                at = (now - timedelta(days=3 if status == "Success" and not number else 0,
                                      minutes=60 - number)).isoformat()
                event = {"id": f"evt-{channel}-{number}", "source_id": config.source_id}
                state.convoy["events"].append({**event, "created_at": at})
                state.convoy["event_deliveries"].append({
                    "id": f"del-{channel}-{number}", "event_id": event["id"], "status": status,
                    "endpoint_id": config.endpoint_id, "source_id": config.source_id,
                    "num_trials": 5 if status == "Failure" else 1, "created_at": at,
                    "updated_at": at, "last_error": "internal text ana@example.com",
                })
            state.medusa_order_alerts.append({
                "id": f"alert-{channel}", "order_id": "order-1", "channel": channel,
                "tenant_id": str(config.tenant_id), "external_order_id": f"{channel}-1001",
                "event_id": f"evt-{channel}-1", "raw_status": "en_camino_al_local",
                "canonical_status": "CREATED", "detected_at": now.isoformat(),
            })

    async def provision(attempt_id: str) -> None:
        if await work._provision(attempt_id):
            await work._cleanup(attempt_id)
        await receive_orders(attempt_id)

    admin_tenants.enqueue_provisioning_task = lambda attempt_id: start(provision, attempt_id)
    admin_tenants.enqueue_cleanup_task = lambda attempt_id: start(work._cleanup, attempt_id)
    admin_licenses.enqueue_license_operation = lambda operation_id: start(
        license_tasks._run, operation_id
    )
    admin_channels.enqueue_channel_change = lambda change_id: start(
        channel_tasks._run, change_id
    )
    # The routes are of Traefik, which is not here.
    admin_webhooks.enqueue_sync_ingress_routes = lambda _tenant_id: None


def main(command: str, *arguments: str) -> None:
    if command == "account":
        asyncio.run(_account(*arguments))
        return
    import uvicorn

    asyncio.run(_create_tables())
    _run_tasks_here()
    uvicorn.run("admin_api.main:app", host="127.0.0.1", port=int(arguments[0]))


if __name__ == "__main__":
    main(*sys.argv[1:])
