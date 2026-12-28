from __future__ import annotations

from typing import Any

import httpx

from admin_api.integrations.protocols import HealthResult, IntegrationError


class HttpAdapter:
    def __init__(
        self,
        *,
        base_url: str,
        scope: str,
        token: str | None = None,
        token_header: str = "Authorization",
        token_prefix: str = "Bearer ",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.scope = scope
        self.token = token
        self.token_header = token_header
        self.token_prefix = token_prefix

    def _headers(self, token_override: str | None = None) -> dict[str, str]:
        token = token_override or self.token
        if not token:
            return {}
        return {self.token_header: f"{self.token_prefix}{token}"}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        token: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        if not self.base_url:
            raise IntegrationError(
                f"{self.scope.upper()}_UNAVAILABLE",
                f"{self.scope} base URL is not configured",
                transient=True,
            )
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers={**self._headers(token), **(headers or {})},
                timeout=20.0,
            ) as client:
                response = await client.request(method, path, params=params, json=json)
        except httpx.HTTPError as exc:
            raise IntegrationError(
                f"{self.scope.upper()}_UNAVAILABLE",
                f"{self.scope} is unreachable",
                transient=True,
            ) from exc
        if response.status_code >= 500:
            raise IntegrationError(
                f"{self.scope.upper()}_UNAVAILABLE",
                f"{self.scope} returned a server error",
                transient=True,
            )
        return response

    def _require_success(self, response: httpx.Response, *, ok: tuple[int, ...] = (200, 201)) -> Any:
        if response.status_code not in ok:
            raise IntegrationError(
                f"{self.scope.upper()}_REQUEST_FAILED",
                f"{self.scope} returned HTTP {response.status_code}",
            )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def _items(self, payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in ("items", "data", "results"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    async def _health(self, path: str) -> HealthResult:
        try:
            response = await self._request("GET", path)
        except IntegrationError:
            return HealthResult(self.scope, False, error_code=f"{self.scope.upper()}_UNAVAILABLE")
        return HealthResult(self.scope, 200 <= response.status_code < 300)
