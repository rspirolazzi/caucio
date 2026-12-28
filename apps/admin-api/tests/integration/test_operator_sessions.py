from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from admin_api.db.base import utcnow
from admin_api.domain.operators import (
    Operator,
    OperatorRole,
    OperatorSession,
    OperatorStatus,
    SessionStage,
)
from admin_api.services.operators import sessions as service
from tests.operator_helpers import open_session

URL = f"/admin/tenants/{uuid.uuid4()}"
WRITE = f"{URL}/reactivate"


async def change(factory, model, **values) -> None:
    async with factory() as session:
        await session.execute(update(model).values(**values))
        await session.commit()


async def row(factory) -> OperatorSession:
    async with factory() as session:
        return (await session.execute(select(OperatorSession))).scalar_one()


async def test_only_the_hash_is_stored(client, session_factory) -> None:
    _, headers = await open_session(session_factory)
    stored = await row(session_factory)
    assert stored.token_hash not in headers["Cookie"]
    # The cookie of a hash is not a session.
    response = await client.get(
        URL, headers={"Cookie": f"__Host-caucio_admin_session={stored.token_hash}"}
    )
    assert response.status_code == 401
    assert (await client.get(URL, headers=headers)).status_code == 404


@pytest.mark.parametrize(
    ("values", "status"),
    [
        ({"last_activity_at": timedelta(minutes=-29)}, 404),
        ({"last_activity_at": timedelta(minutes=-30)}, 401),
        ({"expires_at": timedelta(seconds=-1)}, 401),
        ({"revoked_at": timedelta(seconds=-1)}, 401),
    ],
)
async def test_expiration(client, session_factory, values, status: int) -> None:
    _, headers = await open_session(session_factory)
    now = utcnow()
    await change(
        session_factory, OperatorSession, **{key: now + delta for key, delta in values.items()}
    )
    assert (await client.get(URL, headers=headers)).status_code == status


async def test_a_session_lasts_twelve_hours_at_most(session_factory) -> None:
    for stage, minutes in ((SessionStage.ACTIVE, 720), (SessionStage.SETUP, 15)):
        await open_session(session_factory, stage=stage)
        async with session_factory() as session:
            stored = (
                await session.execute(select(OperatorSession).where(OperatorSession.stage == stage))
            ).scalar_one()
        assert stored.expires_at - stored.created_at == timedelta(minutes=minutes)


async def test_only_the_actions_of_a_person_keep_it_open(client, session_factory) -> None:
    _, headers = await open_session(session_factory)
    before = utcnow() - timedelta(minutes=20)
    await change(session_factory, OperatorSession, last_activity_at=before)
    await client.get(URL, headers={**headers, "X-Background-Request": "1"})
    assert (await row(session_factory)).last_activity_at.minute == before.minute
    await client.get(URL, headers=headers)
    touched = service.as_utc((await row(session_factory)).last_activity_at)
    assert utcnow() - touched < timedelta(minutes=1)
    # Less than a minute later it is not written again.
    await client.get(URL, headers=headers)
    assert service.as_utc((await row(session_factory)).last_activity_at) == touched


async def test_changes_of_the_account_have_effect_at_once(client, session_factory) -> None:
    _, headers = await open_session(session_factory)
    assert (await client.post(WRITE, headers=headers)).status_code == 404
    await change(session_factory, Operator, role=OperatorRole.READ)
    assert (await client.post(WRITE, headers=headers)).status_code == 403
    assert (await client.get(URL, headers=headers)).status_code == 404
    await change(session_factory, Operator, status=OperatorStatus.DISABLED)
    assert (await client.get(URL, headers=headers)).status_code == 401


async def test_revoke_and_clean_up(client, session_factory) -> None:
    first, first_headers = await open_session(session_factory)
    second, second_headers = await open_session(session_factory)
    async with session_factory() as session:
        await service.revoke_operator_sessions(session, first)
        await session.commit()
    assert (await client.get(URL, headers=first_headers)).status_code == 401
    assert (await client.get(URL, headers=second_headers)).status_code == 404
    async with session_factory() as session:
        stored = (
            await session.execute(
                select(OperatorSession.id).where(OperatorSession.operator_id == second)
            )
        ).scalar_one()
        await service.revoke_session(session, stored)
        await session.commit()
    assert (await client.get(URL, headers=second_headers)).status_code == 401
    await change(session_factory, OperatorSession, expires_at=utcnow() - timedelta(days=31))
    await open_session(session_factory)
    assert (await row(session_factory)).revoked_at is None  # The only one left.
