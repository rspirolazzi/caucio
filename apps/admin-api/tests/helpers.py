from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.core.config import Settings
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.operators import OperatorRole
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.fakes import build_fake_stack
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.tenants import InitialUser, TenantCreateRequest, TenantDetail
from admin_api.services.channels.runner import run_change
from admin_api.services.ingestion.reconciliation import sync_tenant_routes
from admin_api.services.licensing.runner import run_operation
from admin_api.services.provisioning.intake import IntakeResult, create_tenant
from admin_api.services.provisioning.orchestrator import run_provisioning_attempt
from admin_api.services.provisioning.queries import load_tenant_detail, load_tenant_summary

OPERATOR = OperatorPrincipal(subject="test-operator", role=OperatorRole.ADMIN)
ADMIN_HEADERS = {"Authorization": "Bearer test-token"}


async def intake_tenant(
    session: AsyncSession,
    *,
    name: str = "Cliente Demo",
    channels: list[str] | None = None,
    plan_code: str = "starter",
    initial_users: list[dict[str, str]] | None = None,
    order_states: list[dict[str, Any]] | None = None,
    idempotency_key: str | None = None,
    stack: Any = None,
) -> IntakeResult:
    request = TenantCreateRequest(
        name=name,
        country_code="AR",
        plan_code=plan_code,
        channels=channels or ["rappi"],
        initial_users=[
            InitialUser(email=user["email"], role=user["role"])
            for user in (
                initial_users
                if initial_users is not None
                else [{"email": "admin@cliente-demo.example", "role": "admin"}]
            )
        ],
        order_states=order_states or [],
    )
    return await create_tenant(
        session,
        request,
        idempotency_key or str(uuid.uuid4()),
        OPERATOR,
        stack or build_fake_stack(),
    )


async def run_attempt(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    stack: Any,
    settings: Settings,
) -> None:
    await run_provisioning_attempt(
        session, attempt_id=attempt_id, stack=stack, settings=settings
    )


async def sync_ingress_routes(
    session_factory: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, stack: Any
) -> None:
    async with session_factory() as session:
        await sync_tenant_routes(session, tenant_id=tenant_id, stack=stack)


async def tenant_detail(session: AsyncSession, tenant_id: uuid.UUID) -> TenantDetail:
    return await load_tenant_detail(session, tenant_id)


async def tenant_summary(session: AsyncSession, tenant_id: uuid.UUID):
    return await load_tenant_summary(session, tenant_id)


def tenant_payload(
    *,
    name: str = "Cliente Demo",
    plan_code: str = "starter",
    channels: list[str] | None = None,
    initial_users: list[dict[str, str]] | None = None,
    order_states: list[dict[str, Any]] | None = None,
) -> dict:
    return {
        "name": name,
        "country_code": "AR",
        "plan_code": plan_code,
        "channels": channels if channels is not None else ["rappi"],
        "initial_users": initial_users
        if initial_users is not None
        else [{"email": "admin@cliente-demo.example", "role": "admin"}],
        "order_states": order_states or [],
    }


def is_failure(exc: BaseException) -> bool:
    return isinstance(exc, IntegrationError)


async def active_tenant(
    session: AsyncSession, client: Any, stack: Any, settings: Settings, **intake: Any
) -> Tenant:
    """A tenant that receives orders: provisioned, with credentials and published routes."""
    result = await intake_tenant(session, stack=stack, **intake)
    await run_attempt(session, attempt_id=result.attempt.id, stack=stack, settings=settings)
    for channel in intake.get("channels") or ["rappi"]:
        response = await client.put(
            f"/admin/tenants/{result.tenant.id}/channels/{channel}/source-config",
            headers=ADMIN_HEADERS, json={"hmac_secret": f"{channel}-secret"},
        )
        assert response.status_code == 200, response.text
    await sync_tenant_routes(session, tenant_id=result.tenant.id, stack=stack)
    await session.refresh(result.tenant)
    assert result.tenant.status == TenantStatus.ACTIVE
    return result.tenant


async def run_license_operation(engine: Any, operation_id: uuid.UUID | str, stack: Any) -> Any:
    """What the worker does, with the engine of the test."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        return await run_operation(
            session, engine=engine, operation_id=uuid.UUID(str(operation_id)), stack=stack
        )


async def run_channel_change(
    engine: Any, change_id: uuid.UUID | str, stack: Any, settings: Settings
) -> str | None:
    """What the worker does, with the engine of the test."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        status = await run_change(
            session,
            engine=engine,
            change_id=uuid.UUID(str(change_id)),
            stack=stack,
            settings=settings,
        )
    return status.value if status else None


async def request_channel(
    client: Any, tenant: Tenant, action: str, channel: str, *, status: int = 202
) -> dict[str, Any]:
    path = f"/admin/tenants/{tenant.id}/channels"
    response = (
        await client.post(path, headers=ADMIN_HEADERS, json={"channel": channel})
        if action == "add"
        else await client.delete(f"{path}/{channel}", headers=ADMIN_HEADERS)
    )
    assert response.status_code == status, response.text
    return response.json()
