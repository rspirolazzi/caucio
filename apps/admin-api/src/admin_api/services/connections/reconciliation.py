"""Find the orders and the changes whose notice never arrived.

Whatever is missing enters as the notice that was lost: by the same source, with the same form
and the same identifier. Nothing here logs what a channel answers: it can carry data of a buyer.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from admin_api.core.config import Settings
from admin_api.core.logging import get_logger
from admin_api.core.metrics import CHANNEL_RECOVERED_NOTICES, CHANNEL_RECOVERIES
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.connections import ChannelConnection, ConnectionStatus
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.channels.base import (
    ChannelClient,
    ChannelError,
    ChannelOrderNotFound,
    ChannelRateLimited,
)
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.integrations.channels.rappi import RappiClient
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.connections.credentials import ChannelClients
from admin_api.services.connections.notices import (
    NEW_ORDER,
    deliver,
    rappi_envelope,
    rappi_event_id,
)
from admin_api.services.ingestion.channel_profiles import (
    PEDIDOSYA_FORMAT,
    RAPPI_FORMAT,
    ChannelSourceProfile,
    get_channel_profile,
)
from admin_api.services.ingestion.order_states import medusa_context

logger = get_logger(__name__)

FORMATS = {Channel.RAPPI: RAPPI_FORMAT, Channel.PEDIDOSYA: PEDIDOSYA_FORMAT}
# A run ends before the next one starts, whatever the channels do.
RUN_SECONDS = 50.0
CONNECTION_SECONDS = 30.0
AT_ONCE = 5
# An order can take a while to appear in the lists of the channel.
OVERLAP = timedelta(minutes=10)
FARTHEST = timedelta(hours=24)
# Rejected credentials are tried again from time to time: the channel can be the one that failed.
REJECTED_AGAIN = timedelta(minutes=10)
# How often the channel is asked for an order without news. Less and less for the forgotten ones.
ASK_AGAIN_SECONDS = 180

_FRACTION = re.compile(r"(T\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)$")


@dataclass(frozen=True)
class _Target:
    connection_id: uuid.UUID
    tenant_id: uuid.UUID
    channel: Channel
    source_url: str
    source_secret_ref: str
    configured_at: datetime
    reconciled_until: datetime | None

    @property
    def profile(self) -> ChannelSourceProfile:
        return get_channel_profile(self.channel, FORMATS[self.channel])


@dataclass(frozen=True)
class _Notice:
    content: bytes
    # When it happened, as far as it is known.
    at: datetime | None


class _NotDelivered(Exception):
    code = "CONVOY_UNAVAILABLE"


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _moment(value: Any) -> datetime | None:
    """Without a time zone nobody knows which moment it is."""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else None


def _attempt(at: datetime | None, now: datetime) -> int:
    """How many times it should have arrived by now. 0 is the notice itself.

    Convoy discards what it already received, but that is not enough to be here: the workflow can
    have failed until its last attempt. So what is still missing changes of identifier every two
    minutes at first, and every half an hour later.
    """
    age = (now - at).total_seconds() if at else 0
    if age < 1800:
        return max(0, int(age // 120))
    return min(99, 14 + int(age // 1800))


def _rewritten(value: Any, attempt: int) -> Any:
    """The same moment for everybody, and another text for the identifier of Convoy."""
    if not attempt or not isinstance(value, str):
        return value
    return _FRACTION.sub(
        lambda found: f"{found[1]}.{(found[2] or '').ljust(7, '0')}{attempt:02d}{found[3]}", value
    )


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _rappi_notice(
    order_id: str, event: str, at: Any, payload: Any, now: datetime, *, first: bool = False
) -> _Notice:
    moment = _moment(at)
    event_id = rappi_event_id(order_id, event)
    if attempt := 0 if first else _attempt(moment, now):
        event_id = f"{event_id}:{attempt}"
    return _Notice(rappi_envelope(event_id, event, moment or now, _json(payload)), moment)


def _dates(order: dict[str, Any]) -> dict[str, Any]:
    dates = order.get("sys")
    return dates if isinstance(dates, dict) else {}


def _pedidosya_notice(
    order: dict[str, Any], now: datetime, *, first: bool = False
) -> _Notice:
    dates = _dates(order)
    updated_at = dates.get("updated_at")
    moment = _moment(updated_at) or _moment(dates.get("created_at"))
    if updated_at:
        attempt = 0 if first else _attempt(moment, now)
        order = {**order, "sys": {**dates, "updated_at": _rewritten(updated_at, attempt)}}
    return _Notice(_json(order).encode("utf-8"), moment)


def _is_behind(known: dict[str, Any] | None, order: dict[str, Any]) -> bool:
    """Whether PedidosYa tells something that is not here."""
    if known is None:
        return True
    here, there = _moment(known.get("updated_at")), _moment(_dates(order).get("updated_at"))
    if here and there:
        # PostgreSQL keeps microseconds and JavaScript milliseconds.
        return there - here >= timedelta(milliseconds=1)
    return known.get("raw_status") != order.get("status")


def _rappi_changes(
    known: dict[str, Any], events: list[dict[str, Any]], store_id: str, now: datetime
) -> list[_Notice]:
    """The events after the last one that is here."""
    names = [str(event["event"]) for event in events]
    last, here = known.get("raw_status"), _moment(known.get("updated_at"))
    if last in names:
        events = events[len(names) - names[::-1].index(last) :]
    elif last != NEW_ORDER and here:
        # The last one said nothing about the state, so it is not in the list.
        events = [e for e in events if (_moment(e.get("event_time")) or now) > here]
    return [
        _rappi_notice(
            known["order_id"],
            str(event["event"]),
            event.get("event_time"),
            {"event": event["event"], "order_id": known["order_id"], "store_id": store_id},
            now,
        )
        for event in events
    ]


class _Recovery:
    """One pass over one connection."""

    def __init__(
        self,
        target: _Target,
        client: ChannelClient,
        store_id: str,
        *,
        stack: Any,
        settings: Settings,
        limits: ChannelLimits,
        instance: tuple[Any, str | None],
        secret: str,
    ) -> None:
        self._target, self._client, self._store_id = target, client, store_id
        self._stack, self._settings, self._limits = stack, settings, limits
        self._instance, self._secret = instance, secret
        self._now = utcnow()
        self.sent = 0

    async def _send(self, notices: list[_Notice]) -> None:
        for notice in notices:
            if not await deliver(
                self._settings,
                self._target.profile,
                self._target.source_url,
                self._secret,
                notice.content,
            ):
                raise _NotDelivered()
            self.sent += 1

    async def _compare(self, order_ids: list[str]) -> dict[str, Any] | None:
        instance, token = self._instance
        try:
            answer: dict[str, Any] = await self._stack.medusa.compare_channel_orders(
                instance, self._target.channel.value, order_ids, internal_token=token
            )
        except IntegrationError as exc:
            logger.warning(
                "channel_orders_not_compared",
                tenant_id=str(self._target.tenant_id),
                channel=self._target.channel.value,
                error_code=exc.code,
            )
            return None
        return answer

    async def run(self) -> datetime | None:
        """Up to when nothing is missing. None if that is not known."""
        rappi = self._target.channel == Channel.RAPPI
        limited: ChannelRateLimited | None = None
        try:
            orders = await self._client.list_orders(self._since(), self._now)
        except ChannelRateLimited as exc:
            # The changes of the orders that are already here do not use this limit in Rappi.
            if not rappi:
                raise
            orders, limited = [], exc
        listed = {self._id(order): order for order in orders if self._id(order)}
        answer = await self._compare(list(listed))
        if answer is None:
            # Convoy keeps them until Medusa comes back. It discards the repeated ones.
            await self._send([self._notice(order, first=True) for order in listed.values()])
            return None
        known = {row["order_id"]: row for row in answer["known"]}
        missing = [
            order
            for order_id, order in listed.items()
            if (order_id not in known if rappi else _is_behind(known.get(order_id), order))
        ]
        notices = [self._notice(order) for order in missing]
        await self._send(notices)
        await self._ask_quiet([row for row in answer["quiet"] if row["order_id"] not in listed])
        if limited:
            raise limited
        # What was delivered is not here yet, and it could never be.
        return min([self._now, *(notice.at or self._since() for notice in notices)])

    def _since(self) -> datetime:
        start = _utc(self._target.reconciled_until or self._target.configured_at)
        return max(start - OVERLAP, self._now - FARTHEST)

    def _id(self, order: dict[str, Any]) -> str:
        if self._target.channel == Channel.RAPPI:
            return RappiClient.order_id(order)
        return str(order.get("order_id") or "")

    def _notice(self, order: dict[str, Any], *, first: bool = False) -> _Notice:
        """`first` is with the identifier of the notice that the channel sent."""
        if self._target.channel == Channel.PEDIDOSYA:
            return _pedidosya_notice(order, self._now, first=first)
        created_at = order["order_detail"].get("created_at")
        return _rappi_notice(
            self._id(order), NEW_ORDER, created_at, order, self._now, first=first
        )

    async def _ask_quiet(self, rows: list[dict[str, Any]]) -> None:
        for row in rows:
            seconds = max(ASK_AGAIN_SECONDS, int(row["quiet_seconds"]) // 20)
            name = f"{self._target.connection_id}:{row['order_id']}"
            if not await self._limits.first_in(name, seconds):
                continue
            try:
                history = await self._client.order_history(row["order_id"])
            except ChannelOrderNotFound:
                continue
            if self._target.channel == Channel.RAPPI:
                await self._send(_rappi_changes(row, history, self._store_id, self._now))
            else:
                await self._send([self._notice(o) for o in history if _is_behind(row, o)])


async def _targets(session: AsyncSession, channel: Channel) -> list[_Target]:
    result = await session.execute(
        select(ChannelConnection, ChannelSourceConfig)
        .join(Tenant, Tenant.id == ChannelConnection.tenant_id)
        .join(
            ChannelSourceConfig,
            (ChannelSourceConfig.tenant_id == Tenant.id)
            & (ChannelSourceConfig.channel == ChannelConnection.channel),
        )
        .where(
            ChannelConnection.channel == channel,
            Tenant.status == TenantStatus.ACTIVE,
            ChannelSourceConfig.status == SourceConfigStatus.CONFIGURED,
            ChannelSourceConfig.verifier_profile_version == FORMATS[channel],
            ChannelSourceConfig.hmac_secret_ref.is_not(None),
            or_(
                ChannelConnection.status == ConnectionStatus.CONNECTED,
                (ChannelConnection.status == ConnectionStatus.CREDENTIALS_REJECTED)
                & (ChannelConnection.checked_at <= utcnow() - REJECTED_AGAIN),
            ),
        )
    )
    targets = [
        _Target(
            connection_id=connection.id,
            tenant_id=connection.tenant_id,
            channel=connection.channel,
            source_url=config.source_url,
            source_secret_ref=config.hmac_secret_ref or "",
            configured_at=connection.configured_at,
            reconciled_until=connection.reconciled_until,
        )
        for connection, config in result
    ]
    await session.commit()
    # So that the ones at the end are not always the same if there is no time for all.
    random.shuffle(targets)
    return targets


async def _reconcile(
    session: AsyncSession,
    target: _Target,
    *,
    stack: Any,
    settings: Settings,
    clients: ChannelClients,
    limits: ChannelLimits,
) -> int:
    instance = await medusa_context(session, target.tenant_id, stack)
    secret = await stack.secret_store.read(target.source_secret_ref)
    store_id = await session.scalar(
        select(ChannelConnection.store_id).where(ChannelConnection.id == target.connection_id)
    )
    await session.commit()
    async with clients.open(session, target.tenant_id, target.channel) as client:
        recovery = _Recovery(
            target, client, store_id or "", stack=stack, settings=settings, limits=limits,
            instance=instance, secret=secret,
        )
        try:
            until = await recovery.run()
        finally:
            if recovery.sent:
                CHANNEL_RECOVERED_NOTICES.labels(channel=target.channel.value).inc(recovery.sent)
                logger.info(
                    "channel_orders_recovered",
                    tenant_id=str(target.tenant_id),
                    channel=target.channel.value,
                    notices=recovery.sent,
                )
    if until is not None:
        await session.execute(
            update(ChannelConnection)
            .where(
                ChannelConnection.id == target.connection_id,
                # An operator can have changed the store meanwhile.
                ChannelConnection.configured_at == target.configured_at,
            )
            .values(reconciled_until=until)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    return recovery.sent


async def reconcile_channel(
    sessionmaker: async_sessionmaker[AsyncSession],
    channel: Channel,
    *,
    stack: Any,
    settings: Settings,
    clients: ChannelClients,
    limits: ChannelLimits,
) -> dict[str, int]:
    """Every connection of the channel. One that fails does not stop the others."""
    async with sessionmaker() as session:
        targets = await _targets(session, channel)
    turn = asyncio.Semaphore(AT_ONCE)
    totals: Counter[str] = Counter(connections=len(targets))

    async def one(target: _Target) -> None:
        async with turn, sessionmaker() as session:
            outcome = "completed"
            try:
                async with asyncio.timeout(CONNECTION_SECONDS):
                    totals["notices"] += await _reconcile(
                        session, target, stack=stack, settings=settings,
                        clients=clients, limits=limits,
                    )
            except ChannelRateLimited:
                outcome = "limited"
                totals["limited"] += 1
            except Exception as exc:  # noqa: BLE001
                outcome = "failed"
                totals["failed"] += 1
                known = isinstance(exc, ChannelError | IntegrationError | _NotDelivered)
                logger.warning(
                    "channel_not_reconciled",
                    tenant_id=str(target.tenant_id),
                    channel=channel.value,
                    # The text of another error could have what the channel answered.
                    error_code=exc.code if known else type(exc).__name__,  # type: ignore[attr-defined]
                )
            CHANNEL_RECOVERIES.labels(channel=channel.value, outcome=outcome).inc()

    try:
        async with asyncio.timeout(RUN_SECONDS):
            await asyncio.gather(*(one(target) for target in targets))
    except TimeoutError:
        totals["unfinished"] += 1
        logger.warning("channel_recovery_without_time", channel=channel.value, **totals)
    return dict(totals)


@asynccontextmanager
async def only_one(engine: AsyncEngine, channel: Channel) -> AsyncIterator[bool]:
    """False if another process is already recovering this channel."""
    if engine.dialect.name != "postgresql":
        yield True
        return
    async with engine.connect() as connection:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        name = {"name": f"channel-recovery:{channel.value}"}
        try:
            taken = await connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtext(:name))"), name
            )
            try:
                yield bool(taken)
            finally:
                if taken:
                    await connection.execute(
                        text("SELECT pg_advisory_unlock(hashtext(:name))"), name
                    )
        except BaseException:
            # The connection may still hold the lock, so it cannot go back to the pool.
            await connection.invalidate()
            raise
