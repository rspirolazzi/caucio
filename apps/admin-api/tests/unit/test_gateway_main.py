from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from admin_api.gateway_main import create_app


@pytest.mark.parametrize(
    ("store", "mode", "allowed"),
    [
        ("local", "real", True),
        ("memory", "fake", True),
        ("memory", "real", False),
        ("docker", "real", False),
        ("docker", "fake", False),
    ],
)
def test_it_does_not_start_without_the_secrets(settings, store, mode, allowed) -> None:
    changed = settings.model_copy(update={"secret_store": store, "integrations_mode": mode})
    if allowed:
        create_app(changed)
        return
    with pytest.raises(RuntimeError, match=f"SECRET_STORE={store}"):
        create_app(changed)


async def test_what_it_publishes(settings) -> None:
    transport = ASGITransport(app=create_app(settings))
    async with AsyncClient(transport=transport, base_url="http://gateway") as client:
        assert (await client.get("/health")).json() == {"status": "ok"}
        assert (await client.get("/metrics")).status_code == 200
        for path in ("/docs", "/openapi.json", "/api/v1/admin/tenants"):
            assert (await client.get(path)).status_code == 404
