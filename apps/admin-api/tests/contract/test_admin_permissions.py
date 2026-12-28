"""Every /admin route, also the ones added later, goes through these checks."""

from __future__ import annotations

import re
import uuid

import pytest

from admin_api.api.deps import OPEN_TO_READERS, SAFE_METHODS
from admin_api.domain.operators import OperatorRole, SessionStage
from admin_api.main import app
from tests.operator_helpers import open_session


def _routes() -> list[tuple[str, str]]:
    """From the published document, which lists the routes of every included router."""
    return sorted(
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/admin")
        for method in operations
    )


ROUTES = _routes()
WRITES = [route for route in ROUTES if route[0] not in SAFE_METHODS]


def _name(method: str, path: str) -> str:
    return app.openapi()["paths"][path][method.lower()]["operationId"]


def _url(path: str) -> str:
    path = path.replace("{channel}", "rappi")
    return re.sub(r"\{\w+\}", str(uuid.uuid4()), path)


def test_all_the_routes_are_listed() -> None:
    assert len(ROUTES) > 20 and len(WRITES) > 8


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_without_a_session(client, method: str, path: str) -> None:
    for headers in ({}, {"Cookie": "__Host-caucio_admin_session=other"}):
        response = await client.request(method, _url(path), headers=headers)
        assert response.status_code == 401, response.text
        assert response.json()["code"] == "UNAUTHORIZED"
        assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_a_reader_only_reads(client, session_factory, method: str, path: str) -> None:
    _, headers = await open_session(session_factory, role=OperatorRole.READ)
    response = await client.request(method, _url(path), headers=headers)
    allowed = method in SAFE_METHODS or _name(method, path) in OPEN_TO_READERS
    assert (response.status_code == 403) is not allowed, response.text
    if not allowed:
        assert response.json()["code"] == "FORBIDDEN"
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_an_account_without_second_factor(
    client, session_factory, method: str, path: str
) -> None:
    _, headers = await open_session(session_factory, stage=SessionStage.SETUP)
    response = await client.request(method, _url(path), headers=headers)
    assert (response.status_code, response.json()["code"]) == (403, "SETUP_REQUIRED")


@pytest.mark.parametrize(("method", "path"), WRITES)
async def test_another_site_cannot_use_the_session(
    client, session_factory, method: str, path: str
) -> None:
    _, headers = await open_session(session_factory)
    del headers["Origin"]
    for origin in ({}, {"Origin": "https://evil.example.com"}, {"Origin": "null"}):
        response = await client.request(method, _url(path), headers={**headers, **origin})
        assert (response.status_code, response.json()["code"]) == (403, "INVALID_ORIGIN")


async def test_the_development_token_only_works_in_its_mode(client, settings, monkeypatch) -> None:
    url = f"/admin/tenants/{uuid.uuid4()}"
    for token, expected in (("test-token", 404), ("other", 401), ("ñ", 401)):
        response = await client.get(url, headers={"Authorization": f"Bearer {token}".encode()})
        assert response.status_code == expected
    monkeypatch.setattr(settings, "auth_mode", "session")
    response = await client.get(url, headers={"Authorization": "Bearer test-token"})
    assert response.status_code == 401


def test_operation_names() -> None:
    names = [_name(*route) for route in ROUTES]
    assert len(set(names)) == len(names)
    assert {"createTenant", "suspendTenant", "changeTenantPlan"} <= set(names)
    assert all(re.fullmatch(r"[a-z][A-Za-z]{1,63}", name) for name in names)
