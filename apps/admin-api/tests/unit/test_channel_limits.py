"""With a real Redis: the count is a script that runs inside it."""

from __future__ import annotations

import asyncio

import pytest
from redis.asyncio import Redis

from admin_api.integrations.channels.base import ChannelRateLimited
from admin_api.integrations.channels.limits import (
    PEDIDOSYA_PER_MINUTE,
    PEDIDOSYA_RECOVERY_PER_MINUTE,
    RAPPI_LIST_SECONDS,
    ChannelLimits,
)

CLIENT = "client-id"


@pytest.fixture
def limits(redis_client) -> ChannelLimits:
    return ChannelLimits(redis_client)


async def _taken(limits: ChannelLimits, times: int, *, recovery: bool) -> int:
    results = await asyncio.gather(
        *(limits.take_pedidosya(CLIENT, recovery=recovery) for _ in range(times)),
        return_exceptions=True,
    )
    assert all(item is None or isinstance(item, ChannelRateLimited) for item in results)
    return results.count(None)


async def test_45_seconds_between_the_queries_of_rappi(limits, redis_client) -> None:
    assert RAPPI_LIST_SECONDS == 45
    await limits.take_rappi_list(CLIENT)
    with pytest.raises(ChannelRateLimited) as exc:
        await limits.take_rappi_list(CLIENT)
    assert 40 <= exc.value.retry_after <= 45
    await limits.take_rappi_list("another account")
    await redis_client.pexpire(limits._key("rappi", CLIENT), 1)
    await asyncio.sleep(0.05)
    await limits.take_rappi_list(CLIENT)


async def test_60_requests_per_minute_to_pedidosya(limits, redis_client) -> None:
    assert PEDIDOSYA_PER_MINUTE == 60
    assert await _taken(limits, 70, recovery=False) == 60
    with pytest.raises(ChannelRateLimited) as exc:
        await limits.take_pedidosya(CLIENT, recovery=False)
    assert 50 <= exc.value.retry_after <= 60
    await limits.take_pedidosya("another account", recovery=False)
    # One of the requests is already older than a minute.
    key = limits._key("pedidosya", CLIENT)
    await redis_client.zincrby(key, -61000, (await redis_client.zrange(key, 0, 0))[0])
    assert await _taken(limits, 5, recovery=False) == 1


async def test_the_recovery_leaves_half_for_the_answers(limits) -> None:
    assert PEDIDOSYA_RECOVERY_PER_MINUTE == 30
    assert await _taken(limits, 40, recovery=True) == 30
    # The answers do not wait for it.
    assert await _taken(limits, 40, recovery=False) == 30


async def test_the_recovery_also_respects_the_total(limits) -> None:
    assert await _taken(limits, 50, recovery=False) == 50
    assert await _taken(limits, 30, recovery=True) == 10


async def test_the_keys_do_not_show_the_account(limits, redis_client) -> None:
    await limits.take_rappi_list(CLIENT)
    await limits.take_pedidosya(CLIENT, recovery=True)
    keys = [key async for key in redis_client.scan_iter()]
    assert len(keys) == 3
    assert not any(CLIENT.encode() in key for key in keys)
    assert all([await redis_client.ttl(key) > 0 for key in keys])


async def test_without_redis_only_the_answers_go_on() -> None:
    limits = ChannelLimits(Redis.from_url("redis://127.0.0.1:1/0"))
    await limits.take_pedidosya(CLIENT, recovery=False)
    with pytest.raises(ChannelRateLimited):
        await limits.take_pedidosya(CLIENT, recovery=True)
    with pytest.raises(ChannelRateLimited):
        await limits.take_rappi_list(CLIENT)
    await limits.close()


async def test_what_is_kept_between_queries(limits, redis_client) -> None:
    assert await limits.recall_rappi_list(CLIENT, "900") is None
    await limits.remember_rappi_list(CLIENT, "900", ["1", "2"])
    assert await limits.recall_rappi_list(CLIENT, "900") == ["1", "2"]
    assert await limits.recall_rappi_list(CLIENT, "901") is None
    assert [await limits.first_in("an-order", 60) for _ in range(2)] == [True, False]
    assert await limits.first_in("another", 60)
    assert await redis_client.ttl("channel-asked:an-order") > 0
