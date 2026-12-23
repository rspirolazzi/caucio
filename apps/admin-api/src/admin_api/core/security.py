from __future__ import annotations

import hmac
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from admin_api.core.config import Settings
from admin_api.core.errors import UnauthorizedError

_JWKS_CACHE: dict[str, tuple[float, jwt.PyJWKSet]] = {}
_JWKS_TTL_SECONDS = 300.0


@dataclass(frozen=True)
class OperatorPrincipal:
    subject: str
    roles: frozenset[str]

    def has_role(self, role: str) -> bool:
        return role in self.roles


def _dev_principal(settings: Settings, token: str) -> OperatorPrincipal:
    expected = settings.dev_bearer_token
    if expected is None or not hmac.compare_digest(token, expected.get_secret_value()):
        raise UnauthorizedError("Invalid operator token")
    return OperatorPrincipal(subject="dev-operator", roles=frozenset({settings.platform_admin_role}))


async def _load_jwks(url: str, *, force_refresh: bool = False) -> jwt.PyJWKSet:
    now = time.monotonic()
    cached = _JWKS_CACHE.get(url)
    if cached is not None and not force_refresh and cached[0] > now:
        return cached[1]
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(url)
        response.raise_for_status()
        jwks = jwt.PyJWKSet.from_dict(response.json())
    _JWKS_CACHE[url] = (time.monotonic() + _JWKS_TTL_SECONDS, jwks)
    return jwks


async def _oidc_principal(settings: Settings, token: str) -> OperatorPrincipal:
    if not settings.oidc_jwks_url or not settings.oidc_issuer or not settings.oidc_audience:
        raise UnauthorizedError("OIDC is not configured")
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid operator token") from exc

    kid = header.get("kid")
    jwks = await _load_jwks(settings.oidc_jwks_url)
    key = next((candidate for candidate in jwks.keys if candidate.key_id == kid), None)
    if key is None:
        jwks = await _load_jwks(settings.oidc_jwks_url, force_refresh=True)
        key = next((candidate for candidate in jwks.keys if candidate.key_id == kid), None)
    if key is None:
        raise UnauthorizedError("Unknown token signing key")

    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key.key,
            algorithms=["RS256", "RS384", "RS512", "ES256", "PS256"],
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid operator token") from exc

    subject = str(claims.get("sub", ""))
    if not subject:
        raise UnauthorizedError("Token does not identify an operator")
    raw_roles = claims.get(settings.oidc_role_claim, [])
    if isinstance(raw_roles, str):
        roles = frozenset(part for part in raw_roles.replace(",", " ").split() if part)
    elif isinstance(raw_roles, list):
        roles = frozenset(str(part) for part in raw_roles)
    else:
        roles = frozenset()
    return OperatorPrincipal(subject=subject, roles=roles)


async def authenticate_token(token: str, settings: Settings) -> OperatorPrincipal:
    if settings.auth_mode == "dev":
        return _dev_principal(settings, token)
    return await _oidc_principal(settings, token)
