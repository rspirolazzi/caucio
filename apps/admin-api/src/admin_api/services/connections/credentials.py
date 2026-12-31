"""The clients of the real channels of a tenant, with its credentials."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from admin_api.integrations.channels.base import (
    ChannelClient,
    ChannelCredentialsRejected,
    ChannelError,
    Credentials,
    TokenCache,
)
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.integrations.channels.pedidosya import PedidosYaClient
from admin_api.integrations.channels.rappi import RappiClient
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.ingestion.order_states import medusa_context

logger = get_logger(__name__)

# The channel is waiting for its own answer meanwhile.
NOTICE_SECONDS = 3.0


class ChannelNotConnected(ChannelError):
    code = "CHANNEL_NOT_CONNECTED"


async def get_connection(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel
) -> ChannelConnection | None:
    return await session.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == tenant_id, ChannelConnection.channel == channel
        )
    )


async def store_credentials(
    secret_store: Any, tenant_id: uuid.UUID, channel: Channel, credentials: Credentials
) -> str:
    """The reference to keep in the connection."""
    value = json.dumps(
        {"client_id": credentials.client_id, "client_secret": credentials.client_secret}
    )
    reference = await secret_store.put(f"channel_credentials:{tenant_id}:{channel.value}", value)
    return str(reference.store_reference)


async def store_webhook_secrets(
    secret_store: Any, tenant_id: uuid.UUID, channel: Channel, secrets: dict[str, str]
) -> str:
    """By event of the channel. PedidosYa has only one, `order`."""
    reference = await secret_store.put(
        f"channel_webhook_secrets:{tenant_id}:{channel.value}", json.dumps(secrets)
    )
    return str(reference.store_reference)


class ChannelClients:
    """What the clients share in a process. The tokens live as long as this object."""

    def __init__(
        self, *, settings: Settings, secret_store: Any, limits: ChannelLimits, medusa: Any = None,
        tokens: TokenCache | None = None,
    ) -> None:
        self._settings = settings
        self.secret_store = secret_store
        # To tell the merchants. Without it, only the operators find out.
        self.medusa = medusa
        # The hour of the last notice of each channel of a tenant.
        self._told: dict[tuple[uuid.UUID, Channel], str] = {}
        self._limits = limits
        self._tokens = tokens or TokenCache()

    def build(self, connection: ChannelConnection, credentials: Credentials) -> ChannelClient:
        production = connection.environment == ConnectionEnvironment.PRODUCTION
        if connection.channel == Channel.RAPPI:
            return RappiClient(
                credentials,
                country=connection.country,
                store_id=connection.store_id,
                production=production,
                tokens=self._tokens,
                limits=self._limits,
                sandbox_url=self._settings.channel_sandbox_rappi_url,
            )
        return PedidosYaClient(
            credentials,
            chain_id=connection.chain_id or "",
            store_id=connection.store_id,
            production=production,
            tokens=self._tokens,
            limits=self._limits,
            sandbox_url=self._settings.channel_sandbox_pedidosya_url,
        )

    async def load(self, connection: ChannelConnection) -> ChannelClient:
        values = json.loads(await self.secret_store.read(connection.credentials_ref))
        return self.build(connection, Credentials(values["client_id"], values["client_secret"]))

    @asynccontextmanager
    async def open(
        self, session: AsyncSession, tenant_id: uuid.UUID, channel: Channel
    ) -> AsyncIterator[ChannelClient]:
        """The client of a connected channel. What it finds out about the credentials is stored."""
        connection = await get_connection(session, tenant_id, channel)
        # Also while it is being connected: the credentials were checked before storing them, and
        # the orders of a channel whose credentials are replaced cannot stop.
        if connection is None:
            raise ChannelNotConnected()
        client = await self.load(connection)
        # Do not keep a transaction open while the channel answers.
        await session.commit()
        try:
            yield client
        except ChannelCredentialsRejected as exc:
            await self._record(session, connection, exc.code)
            await self._tell(session, connection)
            raise
        finally:
            if client.accepted and connection.status == ConnectionStatus.CREDENTIALS_REJECTED:
                await self._record(session, connection, None)

    async def _tell(self, session: AsyncSession, connection: ChannelConnection) -> None:
        """Once an hour, also if several processes find it out: the tenant keeps only one."""
        key, hour = (connection.tenant_id, connection.channel), f"{utcnow():%Y-%m-%dT%H}"
        if self.medusa is None or self._told.get(key) == hour:
            return
        self._told[key] = hour
        try:
            async with asyncio.timeout(NOTICE_SECONDS):
                instance, token = await medusa_context(session, connection.tenant_id, self)
                await session.commit()
                await self.medusa.report_credentials_rejected(
                    instance, connection.channel.value, internal_token=token
                )
        except (IntegrationError, TimeoutError) as exc:
            # The next request tries it again.
            del self._told[key]
            logger.warning(
                "credentials_rejection_not_reported",
                tenant_id=str(connection.tenant_id),
                channel=connection.channel.value,
                error_code=getattr(exc, "code", "TIMEOUT"),
            )

    async def _record(
        self, session: AsyncSession, connection: ChannelConnection, error_code: str | None
    ) -> None:
        status = (
            ConnectionStatus.CREDENTIALS_REJECTED if error_code else ConnectionStatus.CONNECTED
        )
        changed = await session.scalar(
            update(ChannelConnection)
            .where(
                ChannelConnection.id == connection.id,
                # An operator can have replaced them meanwhile, and this says nothing of those.
                ChannelConnection.credentials_ref == connection.credentials_ref,
                ChannelConnection.status.in_(
                    (ConnectionStatus.CONNECTED, ConnectionStatus.CREDENTIALS_REJECTED)
                ),
            )
            .values(status=status, error_code=error_code, checked_at=utcnow())
            .returning(ChannelConnection.id)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        if changed and connection.status != status:
            logger.warning(
                "channel_connection_changed",
                tenant_id=str(connection.tenant_id),
                channel=connection.channel.value,
                status=status.value,
                error_code=error_code,
            )
