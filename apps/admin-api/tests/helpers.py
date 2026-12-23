from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.core.config import Settings
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.tenant import Tenant
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.tenants import InitialUser, TenantCreateRequest, TenantDetail
from admin_api.services.ingestion.reconciliation import reconcile_routes
from admin_api.services.provisioning.intake import IntakeResult, create_tenant
from admin_api.services.provisioning.orchestrator import run_provisioning_attempt
from admin_api.services.provisioning.queries import load_tenant_detail, load_tenant_summary

OPERATOR = OperatorPrincipal(subject="test-operator", roles=frozenset({"platform_admin"}))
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
        tenant = await session.get(Tenant, tenant_id)
        if tenant is not None:
            await reconcile_routes(session, tenant=tenant, stack=stack)
            await session.commit()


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
