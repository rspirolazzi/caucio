from __future__ import annotations

from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from admin_api.core.logging import get_logger

logger = get_logger(__name__)


class InboxSessions:
    """Which subscribers have a token that did not expire.

    Novu keeps a subscriber as online if its WebSocket service stops abruptly. An open page
    renews its token, so without a recent one nobody is there. Without Redis nobody counts as
    connected, and the notifications go by email.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis: Any = redis

    @classmethod
    def from_url(cls, url: str) -> InboxSessions:
        return cls(Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2))

    async def remember(self, subscriber_id: str, seconds: int) -> None:
        try:
            await self._redis.set(f"inbox-session:{subscriber_id}", 1, ex=seconds)
        except RedisError as exc:
            logger.warning("inbox_session_not_stored", error=type(exc).__name__)

    async def is_open(self, subscriber_id: str) -> bool:
        try:
            return bool(await self._redis.exists(f"inbox-session:{subscriber_id}"))
        except RedisError as exc:
            logger.warning("inbox_session_unknown", error=type(exc).__name__)
            return False

    async def aclose(self) -> None:
        await self._redis.aclose()
