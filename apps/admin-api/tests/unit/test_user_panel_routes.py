from __future__ import annotations

import re

import pytest
import yaml

from admin_api.core.config import get_settings
from admin_api.integrations.traefik import build_route_writer
from admin_api.workers import celery_app

UPSTREAM = "http://medusa-backend-shop:9000"


@pytest.fixture
async def published(tmp_path, monkeypatch) -> dict:
    """What Traefik reads: the application and a tenant called `shop`."""
    settings = get_settings().model_copy(
        update={"traefik_dynamic_dir": str(tmp_path), "user_panel_host": "app.localhost"}
    )
    monkeypatch.setattr(celery_app, "settings", settings)
    celery_app.publish_user_panel()
    writer = build_route_writer(settings)
    await writer.upsert_user_panel_route(tenant_slug="shop", upstream_url=UPSTREAM)
    merged: dict = {"routers": {}, "middlewares": {}, "services": {}}
    for file in tmp_path.glob("*.yaml"):
        for section, items in yaml.safe_load(file.read_text("utf-8"))["http"].items():
            assert not set(items) & set(merged[section])
            merged[section].update(items)
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "user-panel-shop.yaml", "user-panel.yaml",
    ]
    return merged


def router(published: dict, method: str, path: str) -> dict:
    """The rules use only Host, Method, PathPrefix and PathRegexp."""

    def matches(rule: str) -> bool:
        methods = re.findall(r"Method\(`(\w+)`\)", rule)
        prefixes = re.findall(r"PathPrefix\(`([^`]+)`\)", rule)
        patterns = re.findall(r"PathRegexp\(`([^`]+)`\)", rule)
        return (
            (not methods or method in methods)
            and all(path.startswith(prefix) for prefix in prefixes)
            and all(re.search(pattern, path) for pattern in patterns)
        )

    found = [item for item in published["routers"].values() if matches(item["rule"])]
    return max(found, key=lambda item: item["priority"])


def limit(published: dict, item: dict) -> int | None:
    limits = [
        published["middlewares"][name]["rateLimit"]
        for name in item.get("middlewares", []) if "rateLimit" in published["middlewares"][name]
    ]
    assert all(value["period"] == "1m" and value["burst"] > 0 for value in limits)
    return limits[0]["average"] if limits else None


@pytest.mark.parametrize(
    ("method", "path", "service", "requests"),
    [
        ("POST", "/api/shop/session", "user-panel-shop", 10),
        # Medusa answers these the same, so they cannot escape the limit.
        ("POST", "/api/shop/Session/", "user-panel-shop", 10),
        ("PUT", "/api/shop/me/password", "user-panel-shop", 10),
        ("PUT", "/api/shop/ME/password/", "user-panel-shop", 10),
        ("DELETE", "/api/shop/session", "user-panel-shop", 600),
        ("GET", "/api/shop/orders/order_01/tracking-link", "user-panel-shop", 600),
        ("POST", "/api/other/session", "user-panel", 10),
        ("GET", "/api/shopping/orders", "user-panel", 10),
        ("GET", "/api/shop", "user-panel", 10),
        ("GET", "/", "user-panel", None),
        ("GET", "/shop/orders", "user-panel", None),
        ("GET", "/config.json", "user-panel", None),
        # As Traefik sees them, already decoded.
        ("GET", "/api/shop/../internal/orders", "user-panel", 10),
        ("GET", "/api/shop/orders/../../internal/orders", "user-panel", 10),
        ("GET", "/api/shop/./orders", "user-panel", 10),
        ("GET", "/api/shop//orders", "user-panel", 10),
        ("GET", "/api/shop/%2e%2e/internal", "user-panel", 10),
        ("GET", "/api/shop/..\\internal", "user-panel", 10),
        ("GET", "/api/shop/..;/internal", "user-panel", 10),
    ],
)
def test_where_each_address_goes(published, method, path, service, requests) -> None:
    item = router(published, method, path)
    assert (item["service"], limit(published, item)) == (service, requests)


def test_only_panel_is_published(published) -> None:
    for name, item in published["routers"].items():
        assert "Host(`app.localhost`)" in item["rule"] and item["entryPoints"] == ["web"]
        if item["service"] == "user-panel-shop":
            changes = [published["middlewares"][step] for step in item["middlewares"]]
            assert changes[1:] == [
                {"stripPrefix": {"prefixes": ["/api/shop"]}}, {"addPrefix": {"prefix": "/panel"}},
            ], name
    servers = {
        name: item["loadBalancer"]["servers"][0]["url"]
        for name, item in published["services"].items()
    }
    assert servers == {"user-panel": "http://user-panel:8080", "user-panel-shop": UPSTREAM}


async def test_no_tenant_can_take_the_name_of_another_route(published, tmp_path) -> None:
    writer = build_route_writer(celery_app.settings)
    for slug in ("unknown", "shop-login", "shop-api"):
        await writer.upsert_user_panel_route(tenant_slug=slug, upstream_url=UPSTREAM)
        text = (tmp_path / f"user-panel-{slug}.yaml").read_text("utf-8")
        for section, items in yaml.safe_load(text)["http"].items():
            assert not set(items) & set(published[section])
        await writer.delete_user_panel_route(slug)
        await writer.delete_user_panel_route(slug)
        assert not (tmp_path / f"user-panel-{slug}.yaml").exists()


async def test_nothing_is_written_without_a_host(tmp_path, monkeypatch) -> None:
    settings = get_settings().model_copy(
        update={"traefik_dynamic_dir": str(tmp_path), "user_panel_host": ""}
    )
    monkeypatch.setattr(celery_app, "settings", settings)
    celery_app.publish_user_panel()
    writer = build_route_writer(settings)
    writer.write_user_panel_route(app_url="http://x")
    await writer.upsert_user_panel_route(tenant_slug="shop", upstream_url=UPSTREAM)
    assert list(tmp_path.iterdir()) == []
