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
