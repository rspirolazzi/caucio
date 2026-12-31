from __future__ import annotations

import os
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from admin_api.core.config import Settings


class TraefikRouteWriter:
    """Maintain the Traefik file-provider routes: webhooks, order tracking and the panels."""

    def __init__(
        self,
        *,
        dynamic_dir: str,
        webhooks_host: str,
        convoy_internal_url: str,
        tracking_host: str = "",
        tracking_page_url: str = "",
        inbox_api_url: str = "",
        inbox_ws_url: str = "",
        user_panel_host: str = "",
        channel_gateway_url: str = "",
    ) -> None:
        self.dynamic_dir = Path(dynamic_dir)
        self.webhooks_host = webhooks_host
        self.convoy_internal_url = convoy_internal_url.rstrip("/")
        self.tracking_host = tracking_host
        self.tracking_page_url = tracking_page_url.rstrip("/")
        self.inbox_api_url = inbox_api_url.rstrip("/")
        self.inbox_ws_url = inbox_ws_url.rstrip("/")
        self.user_panel_host = user_panel_host
        self.channel_gateway_url = channel_gateway_url.rstrip("/")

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

    async def upsert_gateway_route(
        self, *, tenant_slug: str, channel: str, events: Iterable[str], route_name: str
    ) -> None:
        """Only these exact addresses: the rest of the gateway is for the inside."""
        paths = " || ".join(
            f"Path(`/webhooks/{tenant_slug}/{channel}/{event}`)" for event in events
        )
        self._write(
            route_name,
            {
                "http": {
                    "routers": {
                        route_name: {
                            "rule": f"Host(`{self.webhooks_host}`) && ({paths})",
                            "entryPoints": ["web"],
                            "service": "channel-gateway",
                        }
                    },
                    "services": {
                        "channel-gateway": {
                            "loadBalancer": {"servers": [{"url": self.channel_gateway_url}]}
                        }
                    },
                }
            },
        )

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

    def write_simulator_route(self, *, host: str, simulator_url: str) -> None:
        """Without an address, whatever was published before is removed."""
        if not host or not simulator_url:
            self._path("channel-simulator").unlink(missing_ok=True)
            return
        self._write(
            "channel-simulator",
            {
                "http": {
                    "routers": {
                        "channel-simulator": {
                            "rule": f"Host(`{host}`)",
                            "entryPoints": ["web"],
                            "service": "channel-simulator",
                        }
                    },
                    "services": {
                        "channel-simulator": {
                            "loadBalancer": {"servers": [{"url": simulator_url}]}
                        }
                    },
                }
            },
        )

    async def delete_route(self, route_name: str) -> None:
        self._path(route_name).unlink(missing_ok=True)

    async def upsert_tracking_page_route(self) -> None:
        """Publish the page and the inbox of Novu, which are the same for every tenant."""
        if not self.tracking_host:
            return
        await self._upsert_inbox_route()
        # Without their own route, the APIs must not be answered by the page.
        rule = (
            f"Host(`{self.tracking_host}`)"
            " && !PathPrefix(`/api/`) && !PathPrefix(`/novu/`)"
        )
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

    async def _upsert_inbox_route(self) -> None:
        """Publish only what the page uses of Novu. The tokens decide what each one can read."""
        if not self.inbox_api_url or not self.inbox_ws_url:
            await self.delete_route("tracking-inbox")
            return
        # Path, method, service and requests per minute of each client address.
        operations = {
            "session": ("/v1/inbox/session", "POST", "api", 20),
            "list": ("/v1/inbox/notifications", "GET", "api", 60),
            "socket": ("/socket.io/", "GET", "ws", 30),
        }
        routers: dict[str, Any] = {}
        middlewares: dict[str, Any] = {
            "tracking-inbox-strip": {"stripPrefix": {"prefixes": ["/novu"]}}
        }
        for part, (path, method, service, limit) in operations.items():
            name = f"tracking-inbox-{part}"
            routers[name] = {
                "rule": (
                    f"Host(`{self.tracking_host}`)"
                    f" && Path(`/novu{path}`) && Method(`{method}`)"
                ),
                "entryPoints": ["web"],
                "middlewares": [f"limit-{name}", "tracking-inbox-strip"],
                "service": f"tracking-inbox-{service}",
            }
            middlewares[f"limit-{name}"] = {
                "rateLimit": {"average": limit, "period": "1m", "burst": limit // 2}
            }
        self._write(
            "tracking-inbox",
            {
                "http": {
                    "routers": routers,
                    "middlewares": middlewares,
                    "services": {
                        f"tracking-inbox-{name}": {"loadBalancer": {"servers": [{"url": url}]}}
                        for name, url in (("api", self.inbox_api_url), ("ws", self.inbox_ws_url))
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
            f"{name}-inbox": ("/inbox-session", "POST", 20),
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

    def write_user_panel_route(self, *, app_url: str) -> None:
        """Publish the application, which also answers for the tenants that do not exist."""
        if not self.user_panel_host:
            return
        host = f"Host(`{self.user_panel_host}`)"
        service = {"entryPoints": ["web"], "service": "user-panel"}
        # A slug has no underscores, so these names never match the ones of a tenant.
        self._write(
            "user-panel",
            {
                "http": {
                    "routers": {
                        "user-panel_unknown": {
                            "rule": f"{host} && PathPrefix(`/api/`)",
                            "priority": 200,
                            "middlewares": ["user-panel_unknown-limit"],
                            **service,
                        },
                        "user-panel": {"rule": host, "priority": 100, **service},
                    },
                    "middlewares": {
                        "user-panel_unknown-limit": {
                            "rateLimit": {"average": 10, "period": "1m", "burst": 10}
                        }
                    },
                    "services": {"user-panel": {"loadBalancer": {"servers": [{"url": app_url}]}}},
                }
            },
        )

    async def upsert_user_panel_route(self, *, tenant_slug: str, upstream_url: str) -> None:
        """Publish /panel of the tenant's Medusa, and nothing else of it."""
        if not self.user_panel_host:
            return
        name = f"user-panel-{tenant_slug}"
        base = f"/api/{tenant_slug}"
        # Traefik does not resolve `..` nor `//`: only segments that start with a letter or a
        # number match. Medusa ignores the case and a final slash, so the limits do too.
        segment = "[A-Za-z0-9][A-Za-z0-9_.:-]*"
        paths = {
            "login": (400, 10, f"^{base}/(?i:session)/?$", "POST"),
            "password": (400, 10, f"^{base}/(?i:me/password)/?$", "PUT"),
            "api": (300, 600, f"^{base}(/{segment})+/?$", None),
        }
        routers: dict[str, Any] = {}
        middlewares: dict[str, Any] = {
            f"{name}_strip": {"stripPrefix": {"prefixes": [base]}},
            f"{name}_add": {"addPrefix": {"prefix": "/panel"}},
        }
        for part, (priority, limit, path, method) in paths.items():
            rule = f"Host(`{self.user_panel_host}`) && PathRegexp(`{path}`)"
            routers[f"{name}_{part}"] = {
                "rule": f"{rule} && Method(`{method}`)" if method else rule,
                "priority": priority,
                "entryPoints": ["web"],
                "middlewares": [f"{name}_{part}-limit", f"{name}_strip", f"{name}_add"],
                "service": name,
            }
            middlewares[f"{name}_{part}-limit"] = {
                "rateLimit": {"average": limit, "period": "1m", "burst": max(limit // 6, 10)}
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

    async def delete_user_panel_route(self, tenant_slug: str) -> None:
        await self.delete_route(f"user-panel-{tenant_slug}")


def build_route_writer(settings: Settings) -> TraefikRouteWriter:
    return TraefikRouteWriter(
        dynamic_dir=settings.traefik_dynamic_dir or "/tmp/traefik-dynamic",
        webhooks_host=settings.webhooks_host or f"webhooks.{settings.platform_domain}",
        convoy_internal_url=settings.convoy_internal_url,
        tracking_host=settings.tracking_host,
        tracking_page_url=settings.tracking_page_internal_url,
        inbox_api_url=settings.novu_base_url if settings.inbox_enabled else "",
        inbox_ws_url=settings.novu_ws_internal_url if settings.inbox_enabled else "",
        user_panel_host=settings.user_panel_host,
        channel_gateway_url=settings.channel_gateway_url,
    )
