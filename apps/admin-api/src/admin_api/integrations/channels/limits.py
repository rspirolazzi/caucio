"""Limits of requests that each channel documents, shared by every process through Redis."""

from __future__ import annotations

import hashlib
from typing import Any, cast

from redis.asyncio import Redis
from redis.exceptions import RedisError

from admin_api.core.logging import get_logger
from admin_api.integrations.channels.base import ChannelRateLimited

logger = get_logger(__name__)

RAPPI_LIST_SECONDS = 45
PEDIDOSYA_PER_MINUTE = 60
# The rest is always free for the answers to the new orders.
PEDIDOSYA_RECOVERY_PER_MINUTE = PEDIDOSYA_PER_MINUTE // 2

# Requests of the last minute, not of the current one: two bursts around the change of minute
# would exceed the limit. Returns the milliseconds to wait, or 0 if the request was counted.
_TAKE = """
local time = redis.call('TIME')
local now = time[1] * 1000 + math.floor(time[2] / 1000)
local window = 60000
local wait = 0
for i, key in ipairs(KEYS) do
  redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
  if redis.call('ZCARD', key) >= tonumber(ARGV[i]) then
    local first = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    wait = math.max(wait, first[2] + window - now, 1)
  end
end
if wait > 0 then return wait end
for _, key in ipairs(KEYS) do
  redis.call('ZADD', key, now, time[1] .. '-' .. time[2])
  redis.call('PEXPIRE', key, window)
end
return 0
"""


def _seconds(milliseconds: int) -> int:
    return -(-milliseconds // 1000)


class ChannelLimits:
    def __init__(self, redis: Redis) -> None:
        self._redis: Any = redis

    @classmethod
    def from_url(cls, url: str) -> ChannelLimits:
        # Waiting longer would use the time that the merchant has to answer.
        return cls(Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1))

    @staticmethod
    def _key(channel: str, client_id: str) -> str:
        """By account of the channel, that several tenants can share."""
        return f"channel-limit:{channel}:{hashlib.sha256(client_id.encode()).hexdigest()[:32]}"

    async def take_rappi_list(self, client_id: str) -> None:
        """For the queries of orders. Without Redis there is no query: it can wait."""
        key = self._key("rappi", client_id)
        try:
            if await self._redis.set(key, 1, nx=True, ex=RAPPI_LIST_SECONDS):
                return
            remaining = await self._redis.pttl(key)
        except RedisError as exc:
            logger.warning("channel_limits_unavailable", channel="rappi")
            raise ChannelRateLimited(RAPPI_LIST_SECONDS) from exc
        raise ChannelRateLimited(_seconds(remaining))

    async def remember_rappi_list(self, client_id: str, store_id: str, order_ids: list[str]) -> None:
        """For whoever asks before Rappi allows another query. Only identifiers."""
        key = f"{self._key('rappi', client_id)}:{store_id}"
        try:
            await self._redis.set(key, "\n".join(order_ids), ex=RAPPI_LIST_SECONDS)
        except RedisError:
            logger.warning("channel_limits_unavailable", channel="rappi")

    async def recall_rappi_list(self, client_id: str, store_id: str) -> list[str] | None:
        try:
            found = await self._redis.get(f"{self._key('rappi', client_id)}:{store_id}")
        except RedisError:
            return None
        return None if found is None else cast(bytes, found).decode().split("\n")

    async def first_in(self, name: str, seconds: int) -> bool:
        """Whether nobody asked for this in the last seconds. Without Redis, nobody asks."""
        try:
            return bool(await self._redis.set(f"channel-asked:{name}", 1, nx=True, ex=seconds))
        except RedisError:
            return False

    async def take_pedidosya(self, client_id: str, *, recovery: bool) -> None:
        key = self._key("pedidosya", client_id)
        keys, limits = [key], [PEDIDOSYA_PER_MINUTE]
        if recovery:
            keys.append(f"{key}:recovery")
            limits.append(PEDIDOSYA_RECOVERY_PER_MINUTE)
        try:
            wait = await self._redis.eval(_TAKE, len(keys), *keys, *limits)
        except RedisError as exc:
            logger.warning("channel_limits_unavailable", channel="pedidosya")
            if recovery:
                raise ChannelRateLimited(60) from exc
            # Losing an order is worse than a request over the limit, which the channel rejects.
            return
        if wait:
            raise ChannelRateLimited(_seconds(wait))

    async def close(self) -> None:
        await self._redis.aclose()
