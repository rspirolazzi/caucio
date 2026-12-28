from __future__ import annotations

from typing import Any

from admin_api.core.errors import AppError, ConflictError, ErrorCode
from admin_api.core.logging import get_logger
from admin_api.domain.tenant import Tenant
from admin_api.integrations.protocols import IntegrationError, PlanInfo

logger = get_logger(__name__)


def _unavailable() -> AppError:
    return AppError(
        status_code=503,
        code=ErrorCode.LICENSE_SERVICE_UNAVAILABLE,
        detail="The license service is unavailable; nothing was changed",
    )


async def read_plan(stack: Any, plan_code: str) -> tuple[PlanInfo, int]:
    """The plan and its current limit in Keygate."""
    try:
        plan = await stack.keygate.get_plan(plan_code)
    except IntegrationError as exc:
        if exc.code == "KEYGATE_PLAN_NOT_FOUND":
            raise AppError(
                status_code=422,
                code=ErrorCode.PLAN_NOT_FOUND,
                detail="The plan does not exist or is not active",
            ) from exc
        logger.warning("plan_read_failed", plan_code=plan_code, error_code=exc.code)
        raise _unavailable() from exc
    if plan.max_sources is None:
        # Never read as unlimited.
        raise AppError(
            status_code=503,
            code=ErrorCode.PLAN_LIMIT_MISSING,
            detail="The plan has no valid channel limit",
        )
    return plan, int(plan.max_sources)


async def list_plans(stack: Any) -> list[PlanInfo]:
    """The active plans, from the smallest limit to the largest."""
    try:
        plans = await stack.keygate.list_plans()
    except IntegrationError as exc:
        logger.warning("plans_read_failed", error_code=exc.code)
        raise _unavailable() from exc
    return sorted(
        plans, key=lambda plan: (plan.max_sources is None, plan.max_sources or 0, plan.code)
    )


async def plan_limit(stack: Any, plan_code: str) -> int:
    return (await read_plan(stack, plan_code))[1]


def ensure_within_limit(*, limit: int, requested: int) -> None:
    if requested > limit:
        raise ConflictError(
            code=ErrorCode.PLAN_SOURCE_LIMIT_EXCEEDED,
            detail=f"The plan allows {limit} enabled channels and {requested} are needed",
            errors=[{"limit": limit, "requested": requested, "excess": requested - limit}],
        )


async def ensure_room_for_source(tenant: Tenant, *, enabled: int, stack: Any) -> None:
    """Check one more channel. The caller keeps the row of the tenant locked."""
    try:
        tenant.max_sources = await plan_limit(stack, tenant.plan_code)
    except AppError as exc:
        # An outage of Keygate must not stop an active tenant: the last known limit applies.
        if exc.code != ErrorCode.LICENSE_SERVICE_UNAVAILABLE or tenant.max_sources is None:
            raise
    ensure_within_limit(limit=tenant.max_sources, requested=enabled + 1)
