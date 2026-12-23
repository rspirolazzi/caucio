from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

import yaml


class TraefikRouteWriter:
    """Maintain the Traefik file-provider routes for public webhook aliases."""

    def __init__(self, *, dynamic_dir: str, webhooks_host: str, convoy_internal_url: str) -> None:
        self.dynamic_dir = Path(dynamic_dir)
        self.webhooks_host = webhooks_host
        self.convoy_internal_url = convoy_internal_url.rstrip("/")

    def _path(self, route_name: str) -> Path:
        return self.dynamic_dir / f"{route_name}.yaml"

    async def upsert_route(
        self,
        *,
        tenant_slug: str,
        channel: str,
        source_url: str,
        route_name: str,
    ) -> None:
        source_path = urlparse(source_url).path or "/"
        public_path = f"/webhooks/{tenant_slug}/{channel}"
        middleware = f"replace-{route_name}"
        document = {
            "http": {
                "routers": {
                    route_name: {
                        "rule": (
                            f"Host(`{self.webhooks_host}`) && Path(`{public_path}`)"
                        ),
                        "entryPoints": ["web"],
                        "middlewares": [middleware],
                        "service": "convoy-ingress",
                    }
                },
                "middlewares": {
                    middleware: {"replacePath": {"path": source_path}}
                },
                "services": {
                    "convoy-ingress": {
                        "loadBalancer": {
                            "servers": [{"url": self.convoy_internal_url}]
                        }
                    }
                },
            }
        }
        self.dynamic_dir.mkdir(parents=True, exist_ok=True)
        target = self._path(route_name)
        temporary = target.with_suffix(".yaml.tmp")
        temporary.write_text(
            yaml.safe_dump(document, sort_keys=False), encoding="utf-8"
        )
        os.replace(temporary, target)

    async def delete_route(self, route_name: str) -> None:
        self._path(route_name).unlink(missing_ok=True)
