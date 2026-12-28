from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.domain.activity import (
    ActivityOutcome,
    ActivityReference,
    ActivityTarget,
    OperatorActivity,
)
from admin_api.domain.tenant import Tenant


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
