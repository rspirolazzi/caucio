from __future__ import annotations

import pytest
import respx
from sqlalchemy import update

from admin_api.domain.channels import Channel
from admin_api.domain.connections import (
    ChannelConnection,
    ConnectionEnvironment,
    ConnectionStatus,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.channels.base import (
    ChannelCredentialsRejected,
    ChannelUnavailable,
    Credentials,
)
from admin_api.services.connections.credentials import (
    ChannelClients,
    ChannelNotConnected,
    store_credentials,
)

TOKEN = "https://sandbox.partner.deliveryhero.io/v2/oauth/token"
ORDER = "https://sandbox.partner.deliveryhero.io/v2/chains/chain/orders/1"
OLD, NEW = ConnectionStatus.CREDENTIALS_REJECTED, ConnectionStatus.CONNECTED


class NoLimits:
    async def take_pedidosya(self, client_id: str, *, recovery: bool) -> None: ...


@pytest.fixture
async def connection(db_session, fake_stack) -> ChannelConnection:
    tenant = Tenant(
        slug="pizzeria", name="T", country_code="AR", plan_code="starter", status=TenantStatus.ACTIVE
    )
    db_session.add(tenant)
    await db_session.flush()
    row = ChannelConnection(
        tenant_id=tenant.id,
        channel=Channel.PEDIDOSYA,
        environment=ConnectionEnvironment.SANDBOX,
        country="AR",
        store_id="store",
        chain_id="chain",
        status=ConnectionStatus.CONNECTED,
        credentials_ref=await store_credentials(
            fake_stack.secret_store, tenant.id, Channel.PEDIDOSYA, Credentials("client", "the-key")
        ),
    )
    db_session.add(row)
    await db_session.commit()
    return row


@pytest.fixture
def clients(settings, fake_stack) -> ChannelClients:
    return ChannelClients(
        settings=settings, secret_store=fake_stack.secret_store, limits=NoLimits()
    )


@pytest.fixture(autouse=True)
def channel():
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN).respond(json={"access_token": "t", "expires_in": 7200})
        yield router


async def _ask(clients, session, connection) -> str:
    async with clients.open(session, connection.tenant_id, connection.channel) as client:
        return await client.get_status("1")


async def test_the_secret_is_not_in_the_database(connection) -> None:
    assert "the-key" not in connection.credentials_ref


async def test_only_with_a_connection(clients, db_session, connection, channel) -> None:
    with pytest.raises(ChannelNotConnected):
        async with clients.open(db_session, connection.tenant_id, Channel.RAPPI):
            pass
    # While the credentials are replaced, its orders go on.
    connection.status = ConnectionStatus.CONNECTING
    await db_session.commit()
    channel.get(ORDER).respond(json={"status": "RECEIVED"})
    assert await _ask(clients, db_session, connection) == "RECEIVED"
    await db_session.refresh(connection)
    assert connection.status == ConnectionStatus.CONNECTING


async def test_the_rejection_is_stored_until_they_are_accepted(
    clients, db_session, connection, channel
) -> None:
    order = channel.get(ORDER).respond(401)
    with pytest.raises(ChannelCredentialsRejected):
        await _ask(clients, db_session, connection)
    await db_session.refresh(connection)
    assert (connection.status, connection.error_code) == (OLD, "CHANNEL_CREDENTIALS_REJECTED")
    assert connection.checked_at is not None
    # Being down says nothing of the credentials.
    order.respond(503)
    with pytest.raises(ChannelUnavailable):
        await _ask(clients, db_session, connection)
    await db_session.refresh(connection)
    assert connection.status == OLD
    order.respond(json={"status": "RECEIVED"})
    assert await _ask(clients, db_session, connection) == "RECEIVED"
    await db_session.refresh(connection)
    assert (connection.status, connection.error_code) == (NEW, None)


async def test_the_rejection_is_not_for_the_ones_that_replaced_them(
    clients, db_session, session_factory, connection, channel
) -> None:
    channel.get(ORDER).respond(401)
    with pytest.raises(ChannelCredentialsRejected):
        async with clients.open(db_session, connection.tenant_id, connection.channel) as client:
            async with session_factory() as other:
                await other.execute(update(ChannelConnection).values(credentials_ref="new"))
                await other.commit()
            await client.get_status("1")
    await db_session.refresh(connection)
    assert connection.status == NEW
