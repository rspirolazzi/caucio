from __future__ import annotations

from admin_api.integrations.inbox_sessions import InboxSessions


async def test_a_session_is_open_until_its_token_expires(redis_client) -> None:
    sessions = InboxSessions(redis_client)
    assert not await sessions.is_open("t-1:o:1")
    await sessions.remember("t-1:o:1", 300)
    assert await sessions.is_open("t-1:o:1")
    assert not await sessions.is_open("t-2:o:1")
    assert 0 < await redis_client.ttl("inbox-session:t-1:o:1") <= 300
    await redis_client.pexpire("inbox-session:t-1:o:1", 0)
    assert not await sessions.is_open("t-1:o:1")


async def test_without_redis_nobody_is_connected() -> None:
    sessions = InboxSessions.from_url("redis://127.0.0.1:1/0")
    await sessions.remember("t-1:o:1", 300)
    assert not await sessions.is_open("t-1:o:1")
    await sessions.aclose()
