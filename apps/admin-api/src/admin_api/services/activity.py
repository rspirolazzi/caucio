from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.core.errors import ValidationAppError
from admin_api.domain.activity import (
    ActivityOutcome,
    ActivityReference,
    ActivityTarget,
    OperatorActivity,
)
from admin_api.domain.channel_changes import ChannelChange
from admin_api.domain.licensing import LicenseOperation
from admin_api.domain.provisioning import ProvisioningAttempt
from admin_api.domain.tenant import Tenant
from admin_api.schemas.activity import ActivityItem, ActivityPage


@dataclass
class ActivityEntry:
    """An action in progress. Only these fields are stored: never a text from the request."""

    action: str
    correlation_id: str
    actor: str | None = None
    tenant_id: uuid.UUID | None = None
    target_type: ActivityTarget | None = None
    target_id: str | None = None
    reference_type: ActivityReference | None = None
    reference_id: uuid.UUID | None = None
    # Empty while the action is not stored.
    id: uuid.UUID | None = None

    def refer_to(self, kind: ActivityReference, reference_id: uuid.UUID) -> None:
        self.reference_type, self.reference_id = kind, reference_id

    def aim_at(self, kind: ActivityTarget, target_id: str) -> None:
        self.target_type, self.target_id = kind, target_id


async def begin_activity(
    sessions: async_sessionmaker[AsyncSession], entry: ActivityEntry
) -> None:
    """In its own transaction: it stays if the action fails or the process dies."""
    async with sessions() as session:
        if entry.tenant_id is not None and await session.get(Tenant, entry.tenant_id) is None:
            entry.tenant_id = None
        row = OperatorActivity(
            actor=entry.actor,
            action=entry.action,
            tenant_id=entry.tenant_id,
            target_type=entry.target_type,
            target_id=entry.target_id,
            correlation_id=entry.correlation_id,
        )
        session.add(row)
        await session.commit()
        entry.id = row.id


async def finish_activity(
    sessions: async_sessionmaker[AsyncSession],
    entry: ActivityEntry,
    *,
    outcome: ActivityOutcome,
    error_code: str | None = None,
) -> None:
    async with sessions() as session:
        await session.execute(
            update(OperatorActivity)
            .where(OperatorActivity.id == entry.id, OperatorActivity.outcome.is_(None))
            .values(
                outcome=outcome,
                error_code=error_code,
                tenant_id=entry.tenant_id,
                target_type=entry.target_type,
                target_id=entry.target_id,
                reference_type=entry.reference_type,
                reference_id=entry.reference_id,
            )
        )
        await session.commit()


def outcome_of(status_code: int) -> ActivityOutcome:
    if status_code == 202:
        return ActivityOutcome.ACCEPTED
    if status_code < 400:
        return ActivityOutcome.SUCCEEDED
    return ActivityOutcome.REJECTED if status_code < 500 else ActivityOutcome.FAILED


_OPERATIONS: dict[ActivityReference, Any] = {
    ActivityReference.LICENSE_OPERATION: LicenseOperation,
    ActivityReference.CHANNEL_CHANGE: ChannelChange,
    ActivityReference.PROVISIONING_ATTEMPT: ProvisioningAttempt,
}


def _utc(value: datetime) -> datetime:
    try:
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    except OverflowError as exc:
        raise ValidationAppError("The date is out of range") from exc


async def _operation_statuses(
    session: AsyncSession, rows: list[OperatorActivity]
) -> dict[uuid.UUID, str]:
    """By entry. An action answers before its work ends, so the result is in the operation."""
    started = [
        row
        for row in rows
        if row.outcome in (ActivityOutcome.ACCEPTED, ActivityOutcome.SUCCEEDED)
    ]
    statuses: dict[uuid.UUID, str] = {}
    for kind, model in _OPERATIONS.items():
        entries = [row for row in started if row.reference_type == kind]
        if not entries:
            continue
        cleanup_status = getattr(model, "cleanup_status", model.status)
        found = await session.execute(
            select(model.id, model.status, cleanup_status).where(
                model.id.in_({row.reference_id for row in entries})
            )
        )
        operations = {operation_id: rest for operation_id, *rest in found}
        for row in entries:
            if row.reference_id in operations:
                status, cleanup = operations[row.reference_id]
                # The attempt itself stays as failed.
                is_cleanup = row.action == "retryProvisioningCleanup"
                statuses[row.id] = (cleanup if is_cleanup else status).value
    return statuses


async def list_activity(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | None,
    actor: str | None,
    start: datetime | None,
    end: datetime | None,
    cursor: uuid.UUID | None,
    limit: int,
) -> ActivityPage:
    """From newest to oldest. The cursor is the last entry of the previous page."""
    query = select(OperatorActivity, Tenant.name).outerjoin(
        Tenant, Tenant.id == OperatorActivity.tenant_id
    )
    if tenant_id is not None:
        query = query.where(OperatorActivity.tenant_id == tenant_id)
    if actor:
        if "\x00" in actor:  # PostgreSQL fails with it.
            raise ValidationAppError("The author is not valid")
        query = query.where(OperatorActivity.actor == actor.strip().lower())
    start, end = start and _utc(start), end and _utc(end)
    if start and end and start > end:
        # Otherwise it would answer that there was nothing.
        raise ValidationAppError("The period starts after its end")
    if start:
        query = query.where(OperatorActivity.occurred_at >= start)
    if end:
        query = query.where(OperatorActivity.occurred_at < end)
    if cursor is not None:
        # Entries are never deleted, so a cursor stays valid. New ones do not move the pages.
        last = await session.get(OperatorActivity, cursor)
        if last is None:
            raise ValidationAppError("The cursor is not valid")
        query = query.where(
            or_(
                OperatorActivity.occurred_at < last.occurred_at,
                and_(
                    OperatorActivity.occurred_at == last.occurred_at,
                    OperatorActivity.id < last.id,
                ),
            )
        )
    result = await session.execute(
        query.order_by(OperatorActivity.occurred_at.desc(), OperatorActivity.id.desc()).limit(
            limit + 1
        )
    )
    found = [(row, name) for row, name in result]
    page = found[:limit]
    statuses = await _operation_statuses(session, [row for row, _ in page])
    return ActivityPage(
        items=[
            ActivityItem(
                id=row.id,
                occurred_at=_utc(row.occurred_at),
                actor=row.actor,
                action=row.action,
                tenant_id=row.tenant_id,
                tenant_name=name,
                target_type=row.target_type,
                target_id=row.target_id,
                outcome=row.outcome,
                operation_status=statuses.get(row.id),
                error_code=row.error_code,
                correlation_id=row.correlation_id,
            )
            for row, name in page
        ],
        next_cursor=str(page[-1][0].id) if len(found) > limit else None,
    )
