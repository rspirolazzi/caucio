from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ConflictError, ErrorCode, NotFoundError
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.provisioning import (
    AttemptStatus,
    CleanupStatus,
    ProvisioningAttempt,
    can_retry_cleanup,
    can_retry_provisioning,
)
from admin_api.domain.tenant import Tenant, TenantChannel, TenantStatus
from admin_api.schemas.tenants import TenantCreateRequest
from admin_api.services.licensing.plans import ensure_within_limit, plan_limit
from admin_api.services.provisioning.idempotency import request_hash, slugify


@dataclass
class IntakeResult:
    tenant: Tenant
    attempt: ProvisioningAttempt
    replayed: bool


async def latest_attempt(session: AsyncSession, tenant_id: uuid.UUID) -> ProvisioningAttempt | None:
    result = await session.execute(
        select(ProvisioningAttempt)
        .where(ProvisioningAttempt.tenant_id == tenant_id)
        .order_by(ProvisioningAttempt.created_at.desc())
        .limit(1)
    )
    return result.scalars().first()


async def attempt_by_idempotency_key(
    session: AsyncSession, idempotency_key: str
) -> ProvisioningAttempt | None:
    result = await session.execute(
        select(ProvisioningAttempt).where(
            ProvisioningAttempt.idempotency_key == idempotency_key
        )
    )
    return result.scalars().first()


async def _tenant_by_slug(session: AsyncSession, slug: str) -> Tenant | None:
    result = await session.execute(select(Tenant).where(Tenant.slug == slug))
    return result.scalars().first()


async def _tenant_by_id(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant | None:
    result = await session.execute(select(Tenant).where(Tenant.id == tenant_id))
    return result.scalars().first()


def _replay_or_conflict(
    existing: ProvisioningAttempt,
    *,
    expected_hash: str,
    expected_tenant_id: uuid.UUID | None = None,
) -> None:
    if existing.request_hash != expected_hash:
        raise ConflictError(
            code=ErrorCode.IDEMPOTENCY_KEY_REUSED,
            detail="The idempotency key was already used with a different request",
        )
    if expected_tenant_id is not None and existing.tenant_id != expected_tenant_id:
        raise ConflictError(
            code=ErrorCode.IDEMPOTENCY_KEY_REUSED,
            detail="The idempotency key belongs to another tenant operation",
        )


async def create_tenant(
    session: AsyncSession,
    request: TenantCreateRequest,
    idempotency_key: str,
    operator: OperatorPrincipal,
    stack: Any,
) -> IntakeResult:
    payload = request.model_dump(mode="json")
    payload_hash = request_hash(payload)

    existing = await attempt_by_idempotency_key(session, idempotency_key)
    if existing is not None:
        _replay_or_conflict(existing, expected_hash=payload_hash)
        tenant = await _tenant_by_id(session, existing.tenant_id)
        if tenant is None:
            raise ConflictError(
                code=ErrorCode.TENANT_NOT_FOUND,
                detail="The tenant for the existing idempotency key is missing",
            )
        return IntakeResult(tenant=tenant, attempt=existing, replayed=True)

    slug = slugify(request.name)
    if await _tenant_by_slug(session, slug) is not None:
        raise ConflictError(
            code=ErrorCode.TENANT_SLUG_CONFLICT,
            detail="A tenant with the same public identifier already exists",
        )

    max_sources = await plan_limit(stack, request.plan_code)
    ensure_within_limit(limit=max_sources, requested=len(request.channels))

    tenant_id = uuid.uuid4()
    tenant = Tenant(
        id=tenant_id,
        slug=slug,
        name=request.name,
        country_code=request.country_code,
        plan_code=request.plan_code,
        max_sources=max_sources,
        status=TenantStatus.PROVISIONING,
        created_by=operator.subject,
    )
    tenant.channels = [
        TenantChannel(tenant_id=tenant_id, channel=channel) for channel in request.channels
    ]
    attempt = ProvisioningAttempt(
        tenant_id=tenant_id,
        idempotency_key=idempotency_key,
        request_hash=payload_hash,
        request_snapshot=payload,
        status=AttemptStatus.QUEUED,
        cleanup_status=CleanupStatus.NOT_REQUIRED,
        triggered_by=operator.subject,
    )
    session.add(tenant)
    try:
        await session.flush()
        session.add(attempt)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        existing = await attempt_by_idempotency_key(session, idempotency_key)
        if existing is not None:
            _replay_or_conflict(existing, expected_hash=payload_hash)
            existing_tenant = await _tenant_by_id(session, existing.tenant_id)
            if existing_tenant is None:
                raise ConflictError(
                    code=ErrorCode.TENANT_NOT_FOUND,
                    detail="The tenant for the existing idempotency key is missing",
                ) from exc
            return IntakeResult(tenant=existing_tenant, attempt=existing, replayed=True)
        if await _tenant_by_slug(session, slug) is not None:
            raise ConflictError(
                code=ErrorCode.TENANT_SLUG_CONFLICT,
                detail="A tenant with the same public identifier already exists",
            ) from exc
        raise
    return IntakeResult(tenant=tenant, attempt=attempt, replayed=False)


async def create_retry_attempt(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    idempotency_key: str,
    operator: OperatorPrincipal,
) -> IntakeResult:
    payload_hash = request_hash(
        {"action": "retry_provisioning", "tenant_id": str(tenant_id)}
    )
    existing = await attempt_by_idempotency_key(session, idempotency_key)
    if existing is not None:
        _replay_or_conflict(
            existing, expected_hash=payload_hash, expected_tenant_id=tenant_id
        )
        tenant = await _tenant_by_id(session, tenant_id)
        if tenant is None:
            raise NotFoundError(detail="Tenant not found")
        return IntakeResult(tenant=tenant, attempt=existing, replayed=True)

    tenant = await _tenant_by_id(session, tenant_id)
    if tenant is None:
        raise NotFoundError(detail="Tenant not found")
    latest = await latest_attempt(session, tenant_id)
    if latest is None or not can_retry_provisioning(tenant, latest):
        if tenant.status != TenantStatus.PROVISIONING_FAILED:
            raise ConflictError(
                code=ErrorCode.TENANT_NOT_FAILED,
                detail="Only a tenant with a failed provisioning can be retried",
            )
        if latest is not None and latest.cleanup_status in {
            CleanupStatus.PENDING,
            CleanupStatus.RUNNING,
            CleanupStatus.FAILED,
        }:
            raise ConflictError(
                code=ErrorCode.CLEANUP_REQUIRED,
                detail="Provisioning retry is blocked until cleanup completes",
            )
        if latest is not None and latest.status in {AttemptStatus.QUEUED, AttemptStatus.RUNNING}:
            raise ConflictError(
                code=ErrorCode.PROVISIONING_ALREADY_IN_PROGRESS,
                detail="A provisioning attempt is already in progress",
            )
        raise ConflictError(
            code=ErrorCode.TENANT_NOT_FAILED,
            detail="Only a tenant with a failed provisioning can be retried",
        )

    assert latest is not None
    attempt = ProvisioningAttempt(
        tenant_id=tenant_id,
        idempotency_key=idempotency_key,
        request_hash=payload_hash,
        request_snapshot=dict(latest.request_snapshot),
        status=AttemptStatus.QUEUED,
        cleanup_status=CleanupStatus.NOT_REQUIRED,
        triggered_by=operator.subject,
    )
    tenant.status = TenantStatus.PROVISIONING
    session.add(attempt)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        existing = await attempt_by_idempotency_key(session, idempotency_key)
        if existing is not None:
            _replay_or_conflict(
                existing, expected_hash=payload_hash, expected_tenant_id=tenant_id
            )
            existing_tenant = await _tenant_by_id(session, tenant_id)
            if existing_tenant is None:
                raise NotFoundError(detail="Tenant not found") from exc
            return IntakeResult(tenant=existing_tenant, attempt=existing, replayed=True)
        raise ConflictError(
            code=ErrorCode.PROVISIONING_ALREADY_IN_PROGRESS,
            detail="A provisioning attempt is already in progress",
        ) from exc
    return IntakeResult(tenant=tenant, attempt=attempt, replayed=False)


async def request_cleanup_retry(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
) -> ProvisioningAttempt:
    result = await session.execute(
        select(ProvisioningAttempt).where(
            ProvisioningAttempt.id == attempt_id,
            ProvisioningAttempt.tenant_id == tenant_id,
        )
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise NotFoundError(code=ErrorCode.ATTEMPT_NOT_FOUND, detail="Provisioning attempt not found")
    if not can_retry_cleanup(attempt):
        if attempt.cleanup_status in {CleanupStatus.PENDING, CleanupStatus.RUNNING}:
            raise ConflictError(
                code=ErrorCode.CLEANUP_IN_PROGRESS,
                detail="Cleanup is already in progress",
            )
        raise ConflictError(
            code=ErrorCode.CLEANUP_NOT_REQUIRED,
            detail="This attempt does not have a failed cleanup to retry",
        )
    attempt.cleanup_status = CleanupStatus.PENDING
    attempt.cleanup_started_at = None
    attempt.cleanup_finished_at = None
    await session.commit()
    return attempt


async def get_attempt_or_404(
    session: AsyncSession, tenant_id: uuid.UUID, attempt_id: uuid.UUID
) -> ProvisioningAttempt:
    result = await session.execute(
        select(ProvisioningAttempt).where(
            ProvisioningAttempt.id == attempt_id,
            ProvisioningAttempt.tenant_id == tenant_id,
        )
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise NotFoundError(code=ErrorCode.ATTEMPT_NOT_FOUND, detail="Provisioning attempt not found")
    return attempt


def dump_snapshot_value(value: Any) -> Any:
    return value
