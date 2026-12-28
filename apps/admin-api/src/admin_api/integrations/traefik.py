from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from admin_api.core.config import Settings


class TraefikRouteWriter:
    """Maintain the Traefik file-provider routes: webhooks, order tracking and admin panel."""

    def __init__(
        self,
        *,
        dynamic_dir: str,
        webhooks_host: str,
        convoy_internal_url: str,
        tracking_host: str = "",
        tracking_page_url: str = "",
    ) -> None:
        self.dynamic_dir = Path(dynamic_dir)
        self.webhooks_host = webhooks_host
        self.convoy_internal_url = convoy_internal_url.rstrip("/")
        self.tracking_host = tracking_host
        self.tracking_page_url = tracking_page_url.rstrip("/")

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
        self._write(route_name, document)

    def _write(self, route_name: str, document: dict[str, Any]) -> None:
        self.dynamic_dir.mkdir(parents=True, exist_ok=True)
        target = self._path(route_name)
        # Both workers write at startup, so they cannot share the temporary file.
        temporary = target.with_suffix(f".{uuid.uuid4().hex}.tmp")
        temporary.write_text(
            yaml.safe_dump(document, sort_keys=False), encoding="utf-8"
        )
        os.replace(temporary, target)

    def write_admin_panel_route(self, *, host: str, panel_url: str, api_url: str) -> None:
        """Publish the panel, and only the two parts of the API that it uses."""
        prefixes = " || ".join(f"PathPrefix(`/api/{scope}/`)" for scope in ("admin", "auth"))
        entry = {"entryPoints": ["web"]}
        self._write(
            "admin-panel",
            {
                "http": {
                    "routers": {
                        "admin-panel-login": {
                            "rule": f"Host(`{host}`) && Path(`/api/auth/login`)",
                            "priority": 300,
                            "middlewares": ["admin-panel-login-limit", "admin-panel-api-prefix"],
                            "service": "admin-panel-api",
                            **entry,
                        },
                        "admin-panel-api": {
                            "rule": f"Host(`{host}`) && ({prefixes})",
                            "priority": 200,
                            "middlewares": ["admin-panel-api-prefix"],
                            "service": "admin-panel-api",
                            **entry,
                        },
                        "admin-panel": {
                            "rule": f"Host(`{host}`)",
                            "priority": 100,
                            "service": "admin-panel",
                            **entry,
                        },
                    },
                    "middlewares": {
                        "admin-panel-api-prefix": {"stripPrefix": {"prefixes": ["/api"]}},
                        "admin-panel-login-limit": {
                            "rateLimit": {"average": 10, "period": "1m", "burst": 10}
                        },
                    },
                    "services": {
                        "admin-panel-api": {"loadBalancer": {"servers": [{"url": api_url}]}},
                        "admin-panel": {"loadBalancer": {"servers": [{"url": panel_url}]}},
                    },
                }
            },
        )

    async def delete_route(self, route_name: str) -> None:
        self._path(route_name).unlink(missing_ok=True)

    async def upsert_tracking_page_route(self) -> None:
        """Publish the page, which is the same for every tenant."""
        if not self.tracking_host:
            return
        # Without its own route, the API of a tenant must not be answered by the page.
        rule = f"Host(`{self.tracking_host}`) && !PathPrefix(`/api/`)"
        self._write(
            "tracking-page",
            {
                "http": {
                    "routers": {
                        "tracking-page": {
                            "rule": rule,
                            "entryPoints": ["web"],
                            "service": "tracking-page",
                        }
                    },
                    "services": {
                        "tracking-page": {
                            "loadBalancer": {"servers": [{"url": self.tracking_page_url}]}
                        }
                    },
                }
            },
        )

    async def upsert_tracking_route(self, *, tenant_slug: str, upstream_url: str) -> None:
        """Publish only the public tracking operations of the tenant's Medusa."""
        if not self.tracking_host:
            return
        name = f"tracking-{tenant_slug}"
        # Suffix of the path, method and requests per minute of each client address.
        operations = {
            name: ("", "GET", 60),
            f"{name}-preferences": ("/preferences", "PUT", 20),
            f"{name}-telegram": ("/telegram-link", "POST", 6),
        }
        routers: dict[str, Any] = {}
        middlewares: dict[str, Any] = {}
        for router, (path, method, limit) in operations.items():
            routers[router] = {
                "rule": (
                    f"Host(`{self.tracking_host}`)"
                    f" && Path(`/api/{tenant_slug}/tracking{path}`) && Method(`{method}`)"
                ),
                "entryPoints": ["web"],
                "middlewares": [f"limit-{router}", f"replace-{router}"],
                "service": name,
            }
            middlewares[f"limit-{router}"] = {
                "rateLimit": {"average": limit, "period": "1m", "burst": limit // 2}
            }
            middlewares[f"replace-{router}"] = {
                "replacePath": {"path": f"/public/tracking{path}"}
            }
        self._write(
            name,
            {
                "http": {
                    "routers": routers,
                    "middlewares": middlewares,
                    "services": {name: {"loadBalancer": {"servers": [{"url": upstream_url}]}}},
                }
            },
        )

    async def delete_tracking_route(self, tenant_slug: str) -> None:
        await self.delete_route(f"tracking-{tenant_slug}")


def build_route_writer(settings: Settings) -> TraefikRouteWriter:
    return TraefikRouteWriter(
        dynamic_dir=settings.traefik_dynamic_dir or "/tmp/traefik-dynamic",
        webhooks_host=settings.webhooks_host or f"webhooks.{settings.platform_domain}",
        convoy_internal_url=settings.convoy_internal_url,
        tracking_host=settings.tracking_host,
        tracking_page_url=settings.tracking_page_internal_url,
    )
