from __future__ import annotations

import re
from pathlib import Path

import httpx

import channel_simulator
from channel_simulator.main import app


async def test_health() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://simulator") as client:
        response = await client.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_shares_no_code_with_the_platform() -> None:
    files = list(Path(channel_simulator.__file__).parent.rglob("*.py"))
    assert files
    for file in files:
        code = file.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+admin_api", code, re.MULTILINE), file
