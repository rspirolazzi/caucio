from __future__ import annotations

import yaml

from admin_api.integrations.traefik import TraefikRouteWriter


async def test_traefik_route_alias_and_atomic_replacement(tmp_path) -> None:
    writer = TraefikRouteWriter(
        dynamic_dir=str(tmp_path),
        webhooks_host="webhooks.localhost",
        convoy_internal_url="http://convoy:5005",
    )
    await writer.upsert_route(
        tenant_slug="cliente-demo",
        channel="rappi",
        source_url="http://convoy:5005/ingest/source-1",
        route_name="webhook-cliente-demo-rappi",
    )
    target = tmp_path / "webhook-cliente-demo-rappi.yaml"
    assert target.is_file()
    assert not list(tmp_path.glob("*.tmp"))
    document = yaml.safe_load(target.read_text(encoding="utf-8"))
    router = document["http"]["routers"]["webhook-cliente-demo-rappi"]
    assert router["rule"] == (
        "Host(`webhooks.localhost`) && Path(`/webhooks/cliente-demo/rappi`)"
    )
    assert router["entryPoints"] == ["web"]
    middleware = document["http"]["middlewares"]["replace-webhook-cliente-demo-rappi"]
    assert middleware["replacePath"]["path"] == "/ingest/source-1"
    service = document["http"]["services"]["convoy-ingress"]["loadBalancer"]["servers"][0]
    assert service["url"] == "http://convoy:5005"

    await writer.upsert_route(
        tenant_slug="cliente-demo",
        channel="rappi",
        source_url="http://convoy:5005/ingest/source-2",
        route_name="webhook-cliente-demo-rappi",
    )
    updated = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert (
        updated["http"]["middlewares"]["replace-webhook-cliente-demo-rappi"]["replacePath"][
            "path"
        ]
        == "/ingest/source-2"
    )
    await writer.delete_route("webhook-cliente-demo-rappi")
    await writer.delete_route("webhook-cliente-demo-rappi")
    assert not target.exists()


async def test_two_channels_use_distinct_routes(tmp_path) -> None:
    writer = TraefikRouteWriter(
        dynamic_dir=str(tmp_path),
        webhooks_host="webhooks.localhost",
        convoy_internal_url="http://convoy:5005",
    )
    for channel, source in (("rappi", "source-rappi"), ("pedidosya", "source-pedidosya")):
        await writer.upsert_route(
            tenant_slug="cliente-demo",
            channel=channel,
            source_url=f"http://convoy:5005/ingest/{source}",
            route_name=f"webhook-cliente-demo-{channel}",
        )
    assert sorted(path.name for path in tmp_path.glob("*.yaml")) == [
        "webhook-cliente-demo-pedidosya.yaml",
        "webhook-cliente-demo-rappi.yaml",
    ]


def tracking_writer(tmp_path, **changes) -> TraefikRouteWriter:
    return TraefikRouteWriter(**{
        "dynamic_dir": str(tmp_path),
        "webhooks_host": "webhooks.localhost",
        "convoy_internal_url": "http://convoy:5005",
        "tracking_host": "track.localhost",
        "tracking_page_url": "http://tracking-page:8080",
        **changes,
    })


async def test_tracking_publishes_its_operations_with_a_limit(tmp_path) -> None:
    writer = tracking_writer(tmp_path)
    await writer.upsert_tracking_route(
        tenant_slug="cliente-demo", upstream_url="http://medusa-backend-cliente-demo:9000"
    )
    document = yaml.safe_load((tmp_path / "tracking-cliente-demo.yaml").read_text("utf-8"))["http"]
    published = {}
    for router in document["routers"].values():
        limit, replace = (document["middlewares"][name] for name in router["middlewares"])
        assert limit["rateLimit"]["average"] > 0
        published[router["rule"]] = replace["replacePath"]["path"]
        assert document["services"][router["service"]]["loadBalancer"]["servers"] == [
            {"url": "http://medusa-backend-cliente-demo:9000"}
        ]
    base = "Host(`track.localhost`) && Path(`/api/cliente-demo/tracking"
    assert published == {
        f"{base}`) && Method(`GET`)": "/public/tracking",
        f"{base}/preferences`) && Method(`PUT`)": "/public/tracking/preferences",
        f"{base}/inbox-session`) && Method(`POST`)": "/public/tracking/inbox-session",
        f"{base}/telegram-link`) && Method(`POST`)": "/public/tracking/telegram-link",
    }
    await writer.delete_tracking_route("cliente-demo")
    await writer.delete_tracking_route("cliente-demo")
    assert list(tmp_path.iterdir()) == []


async def test_the_tracking_page_does_not_answer_for_the_api(tmp_path) -> None:
    await tracking_writer(tmp_path).upsert_tracking_page_route()
    document = yaml.safe_load((tmp_path / "tracking-page.yaml").read_text("utf-8"))["http"]
    assert document["routers"]["tracking-page"]["rule"] == (
        "Host(`track.localhost`) && !PathPrefix(`/api/`) && !PathPrefix(`/novu/`)"
    )


async def test_the_inbox_publishes_only_what_the_page_uses(tmp_path) -> None:
    writer = tracking_writer(
        tmp_path, inbox_api_url="http://novu-api:3000/", inbox_ws_url="http://novu-ws:3002"
    )
    await writer.upsert_tracking_page_route()
    document = yaml.safe_load((tmp_path / "tracking-inbox.yaml").read_text("utf-8"))["http"]
    published = {}
    for router in document["routers"].values():
        limit, strip = (document["middlewares"][name] for name in router["middlewares"])
        assert limit["rateLimit"]["average"] > 0
        assert strip == {"stripPrefix": {"prefixes": ["/novu"]}}
        servers = document["services"][router["service"]]["loadBalancer"]["servers"]
        published[router["rule"]] = servers[0]["url"]
    base = "Host(`track.localhost`) && Path(`/novu"
    assert published == {
        f"{base}/v1/inbox/session`) && Method(`POST`)": "http://novu-api:3000",
        f"{base}/v1/inbox/notifications`) && Method(`GET`)": "http://novu-api:3000",
        f"{base}/socket.io/`) && Method(`GET`)": "http://novu-ws:3002",
    }
    # Turning the inbox off removes what was published.
    await tracking_writer(tmp_path).upsert_tracking_page_route()
    assert [path.name for path in tmp_path.iterdir()] == ["tracking-page.yaml"]


async def test_without_a_tracking_host_nothing_is_published(tmp_path) -> None:
    writer = tracking_writer(tmp_path, tracking_host="")
    await writer.upsert_tracking_page_route()
    await writer.upsert_tracking_route(tenant_slug="demo", upstream_url="http://x")
    assert list(tmp_path.iterdir()) == []


async def test_the_gateway_only_publishes_the_notices(tmp_path) -> None:
    writer = TraefikRouteWriter(
        dynamic_dir=str(tmp_path),
        webhooks_host="webhooks.localhost",
        convoy_internal_url="http://convoy:5005",
        channel_gateway_url="http://channel-gateway:8000/",
    )
    await writer.upsert_gateway_route(
        tenant_slug="uno", channel="rappi", events=["new-order", "ping"], route_name="webhook-uno-rappi"
    )
    document = yaml.safe_load((tmp_path / "webhook-uno-rappi.yaml").read_text(encoding="utf-8"))
    assert document["http"] == {
        "routers": {
            "webhook-uno-rappi": {
                "rule": "Host(`webhooks.localhost`) && (Path(`/webhooks/uno/rappi/new-order`)"
                " || Path(`/webhooks/uno/rappi/ping`))",
                "entryPoints": ["web"],
                "service": "channel-gateway",
            }
        },
        "services": {
            "channel-gateway": {
                "loadBalancer": {"servers": [{"url": "http://channel-gateway:8000"}]}
            }
        },
    }
