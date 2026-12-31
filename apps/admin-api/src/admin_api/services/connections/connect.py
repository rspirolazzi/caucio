"""Connect a channel of a tenant to its real account, and disconnect it.

What an operator asks is accepted here. The worker does the rest: `services/channels/runner.py`.
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.core.logging import get_logger
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.connections import (
    ChannelConnection,
    ConnectionEnvironment,
    ConnectionStatus,
)
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.integrations.channels.base import (
    ChannelClient,
    ChannelCredentialsRejected,
    ChannelError,
    ChannelStoreNotFound,
    Credentials,
)
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.connections.credentials import (
    ChannelClients,
    ChannelNotConnected,
    get_connection,
    store_credentials,
    store_webhook_secrets,
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class ConnectionData:
    """What an operator writes. The secrets are not in its representation."""

    environment: ConnectionEnvironment
    country: str
    store_id: str
    chain_id: str | None
    credentials: Credentials
    # PedidosYa gives it to the operator. Rappi gives its own when its notices are registered.
    webhook_secret: str | None = field(default=None, repr=False)

    def describes(self, connection: ChannelConnection) -> bool:
        """Whether it is the same store of the same environment."""
        return (self.environment, self.store_id, self.chain_id) == (
            connection.environment,
            connection.store_id,
            connection.chain_id,
        )


@asynccontextmanager
async def channel_clients(
    settings: Settings, secret_store: Any, medusa: Any = None
) -> AsyncIterator[ChannelClients]:
    """For one request or one task. `channel-gateway` keeps its own."""
    limits = ChannelLimits.from_url(settings.redis_url)
    try:
        yield ChannelClients(
            settings=settings, secret_store=secret_store, limits=limits, medusa=medusa
        )
    finally:
        await limits.close()


async def check_store(client: ChannelClient) -> None:
    if not await client.check_store():
        raise ChannelStoreNotFound()


async def check_data(clients: ChannelClients, channel: Channel, data: ConnectionData) -> None:
    """Before anything is stored."""
    candidate = ChannelConnection(channel=channel)
    _describe(candidate, data)
    await check_store(clients.build(candidate, data.credentials))


def _describe(connection: ChannelConnection, data: ConnectionData) -> None:
    connection.environment = data.environment
    connection.country = data.country
    connection.store_id = data.store_id
    connection.chain_id = data.chain_id


async def delete_secrets(secret_store: Any, references: list[str | None]) -> None:
    """What nobody uses any more. If it fails, there is nothing that the operator can do."""
    for reference in references:
        if not reference:
            continue
        try:
            await secret_store.delete(reference)
        except Exception as exc:  # noqa: BLE001
            logger.error("channel_secret_not_deleted", error_type=type(exc).__name__)


async def write_connection(
    session: AsyncSession,
    connection: ChannelConnection | None,
    *,
    tenant_id: uuid.UUID,
    channel: Channel,
    data: ConnectionData,
    secret_store: Any,
) -> tuple[ChannelConnection, list[str | None], list[str | None]]:
    """The connection, the secrets that it stops using, and the new ones."""
    before: list[str | None] = []
    webhook_ref = None
    if connection is not None:
        before = [connection.credentials_ref, connection.webhook_secrets_ref]
        if data.describes(connection):
            # The notices of Rappi are signed with them until it gives the new ones.
            webhook_ref = connection.webhook_secrets_ref
        else:
            connection.reconciled_until = None
    else:
        connection = ChannelConnection(tenant_id=tenant_id, channel=channel)
        session.add(connection)
    _describe(connection, data)
    connection.credentials_ref = await store_credentials(
        secret_store, tenant_id, channel, data.credentials
    )
    if data.webhook_secret:
        webhook_ref = await store_webhook_secrets(
            secret_store, tenant_id, channel, {"order": data.webhook_secret}
        )
    connection.webhook_secrets_ref = webhook_ref
    connection.status = ConnectionStatus.CONNECTING
    connection.error_code = None
    connection.checked_at = connection.configured_at = utcnow()
    # Some stores keep the same reference for the new value.
    now = [connection.credentials_ref, webhook_ref]
    return (
        connection,
        [reference for reference in before if reference not in now],
        [reference for reference in now if reference not in before],
    )


async def set_source_secret(
    session: AsyncSession,
    *,
    config: ChannelSourceConfig,
    connection: ChannelConnection,
    profile_version: str,
    secret_store: Any,
) -> None:
    """The format of the channel, and the secret with which Convoy checks its notices."""
    current = None
    if config.hmac_secret_ref and config.verifier_profile_version == profile_version:
        current = await secret_store.read(config.hmac_secret_ref)
    if connection.channel == Channel.RAPPI:
        # `channel-gateway` signs with it, so it is only of the platform.
        wanted = current or secrets.token_hex(32)
    else:
        stored = await secret_store.read(connection.webhook_secrets_ref or "")
        wanted = json.loads(stored)["order"]
    config.verifier_profile_version = profile_version
    if wanted == current:
        return
    previous = config.hmac_secret_ref
    name = f"channel_hmac_secret:{connection.tenant_id}:{connection.channel.value}"
    config.hmac_secret_ref = (await secret_store.put(name, wanted)).store_reference
    await session.commit()
    if previous != config.hmac_secret_ref:
        await delete_secrets(secret_store, [previous])


async def register_notices(
    session: AsyncSession,
    *,
    client: ChannelClient,
    connection: ChannelConnection,
    address: str,
    secret_store: Any,
) -> None:
    """From here on the channel sends its notices, each event signed with the secret it gives."""
    previous = connection.webhook_secrets_ref
    known = json.loads(await secret_store.read(previous)) if previous else {}
    current = dict(known)
    try:
        await client.register(address, current)
    finally:
        # Also after a failure: the channel already signs some events with the new ones.
        if current != known:
            await _replace_webhook_secrets(session, connection, current, secret_store)


async def _replace_webhook_secrets(
    session: AsyncSession,
    connection: ChannelConnection,
    current: dict[str, str],
    secret_store: Any,
) -> None:
    previous = connection.webhook_secrets_ref
    connection.webhook_secrets_ref = await store_webhook_secrets(
        secret_store, connection.tenant_id, connection.channel, current
    )
    await session.commit()
    if previous != connection.webhook_secrets_ref:
        await delete_secrets(secret_store, [previous])


async def stop_notices(clients: ChannelClients, connection: ChannelConnection) -> None:
    """With credentials that do not work there is no way to do it: the channel gets a 404."""
    try:
        await (await clients.load(connection)).unregister()
    except (ChannelCredentialsRejected, IntegrationError) as exc:
        logger.warning(
            "channel_notices_not_stopped",
            tenant_id=str(connection.tenant_id),
            channel=connection.channel.value,
            error_code=exc.code,
        )


async def forget_connection(
    session: AsyncSession, connection: ChannelConnection, secret_store: Any
) -> None:
    for reference in (connection.credentials_ref, connection.webhook_secrets_ref):
        if reference:
            await secret_store.delete(reference)
    await session.delete(connection)


async def disconnect_everything(
    session: AsyncSession, *, tenant_id: uuid.UUID, clients: ChannelClients
) -> list[str]:
    """For a tenant that is deleted. Returns the codes of what failed."""
    errors = []
    connections = await session.scalars(
        select(ChannelConnection).where(ChannelConnection.tenant_id == tenant_id)
    )
    for connection in connections.all():
        try:
            await stop_notices(clients, connection)
            await forget_connection(session, connection, clients.secret_store)
        except (ChannelError, IntegrationError) as exc:
            errors.append(exc.code)
    return errors


async def recheck(
    session: AsyncSession, *, tenant_id: uuid.UUID, channel: Channel, clients: ChannelClients
) -> None:
    """Ask the channel again with what is stored. A rejection is also a result."""
    connection = await get_connection(session, tenant_id, channel)
    if connection is None or connection.status == ConnectionStatus.CONNECTING:
        raise ChannelNotConnected()
    reference = connection.credentials_ref
    error_code = None
    try:
        async with clients.open(session, tenant_id, channel) as client:
            await check_store(client)
    except ChannelCredentialsRejected:
        # Whoever opens the client already stored it.
        return
    except ChannelStoreNotFound as exc:
        error_code = exc.code
    await session.execute(
        update(ChannelConnection)
        .where(
            ChannelConnection.id == connection.id, ChannelConnection.credentials_ref == reference
        )
        .values(error_code=error_code, checked_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
