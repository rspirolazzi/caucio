from __future__ import annotations

import re

import pytest
import yaml
from fastapi.testclient import TestClient

from admin_api.core.config import get_settings
from admin_api.integrations.traefik import build_route_writer
from admin_api.main import app
from admin_api.workers import celery_app


@pytest.fixture
def published(tmp_path, monkeypatch) -> dict:
    settings = get_settings().model_copy(
        update={"traefik_dynamic_dir": str(tmp_path), "admin_panel_host": "admin.localhost"}
    )
    monkeypatch.setattr(celery_app, "settings", settings)
    celery_app.publish_admin_panel()
    return yaml.safe_load((tmp_path / "admin-panel.yaml").read_text("utf-8"))["http"]


def _service(published: dict, path: str) -> str:
    """The rules of this file use only Host, Path and PathPrefix."""

    def matches(rule: str) -> bool:
        prefixes = re.findall(r"PathPrefix\(`([^`]+)`\)", rule)
        exact = re.findall(r"(?<!\w)Path\(`([^`]+)`\)", rule)
        return not prefixes + exact or path in exact or path.startswith(tuple(prefixes))

    routers = [item for item in published["routers"].values() if matches(item["rule"])]
    return max(routers, key=lambda item: item["priority"])["service"]


def test_only_two_parts_of_the_api_are_published(published) -> None:
    assert all("Host(`admin.localhost`)" in item["rule"] for item in published["routers"].values())
    for path in ("/api/admin/tenants", "/api/auth/login", "/api/auth/session"):
        assert _service(published, path) == "admin-panel-api"
    for path in ("/", "/tenants", "/api/internal/notifications/deliveries", "/api/metrics",
                 "/api/health", "/api/docs", "/api/openapi.json", "/api/administration", "/metrics"):
        assert _service(published, path) == "admin-panel"


def test_the_login_has_a_limit(published) -> None:
    login = published["routers"]["admin-panel-login"]
    limit = published["middlewares"][login["middlewares"][0]]["rateLimit"]
    assert (limit["average"], limit["period"], limit["burst"]) == (10, "1m", 10)
    assert login["priority"] > published["routers"]["admin-panel-api"]["priority"]


@pytest.mark.parametrize(
    "path", ["/admin/../metrics", "/admin/%2e%2e/metrics", "/admin/..%2fmetrics", "/auth/../health"]
)
async def test_the_api_does_not_simplify_a_path(path: str) -> None:
    """Traefik passes it as it came, so the API is what keeps it closed."""
    from urllib.parse import unquote

    sent = []
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
        "scheme": "http", "path": unquote(path), "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": [], "client": ("127.0.0.1", 1), "server": ("test", 80),
    }

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    await app(scope, receive, send)
    assert sent[0]["status"] == 404
    assert TestClient(app).get("/metrics").status_code == 200


def test_nothing_is_written_without_a_host(tmp_path, monkeypatch) -> None:
    settings = get_settings().model_copy(update={"traefik_dynamic_dir": str(tmp_path)})
    assert settings.admin_panel_host == ""
    monkeypatch.setattr(celery_app, "settings", settings)
    celery_app.publish_admin_panel()
    assert list(tmp_path.iterdir()) == [] and build_route_writer(settings).dynamic_dir == tmp_path
