from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from admin_api.core.config import Settings
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.docker_runtime import DockerRuntime
from admin_api.integrations.fakes import FakeStack, build_fake_stack
from admin_api.integrations.health import HttpHealthProbe
from admin_api.integrations.keygate import KeygateAdapter
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.n8n import N8nAdapter
from admin_api.integrations.novu import NovuAdapter
from admin_api.integrations.postgres_admin import PostgresAdmin
from admin_api.integrations.secrets import (
    DockerSecretStore,
    LocalFileSecretStore,
    MemorySecretStore,
)
from admin_api.integrations.traefik import TraefikRouteWriter, build_route_writer


@dataclass
class IntegrationStack:
    keygate: KeygateAdapter
    convoy: ConvoyAdapter
    n8n: N8nAdapter
    postgres_admin: PostgresAdmin
    docker_runtime: DockerRuntime
    medusa: MedusaAdapter
    secret_store: Any
    health_probe: HttpHealthProbe
    traefik: TraefikRouteWriter
    novu: NovuAdapter


@lru_cache
def _cached_fake_stack(failure_step: str, latency_seconds: float) -> FakeStack:
    return build_fake_stack(failure_step, latency_seconds)


def clear_cached_fake_stack() -> None:
    _cached_fake_stack.cache_clear()


def _secret_token(value: Any) -> str | None:
    if value is None:
        return None
    return value.get_secret_value()


def build_novu_adapter(settings: Settings) -> Any:
    """Build only the Novu adapter: the gateway does not need Docker or the other services."""
    if settings.integrations_mode == "fake":
        return build_integration_stack(settings).novu
    return NovuAdapter(
        base_url=settings.novu_base_url, secret_key=_secret_token(settings.novu_secret_key)
    )


def build_keygate_adapter(settings: Settings) -> KeygateAdapter:
    return KeygateAdapter(
        base_url=settings.keygate_base_url,
        token=_secret_token(settings.keygate_api_token),
        product_id=settings.keygate_product_id,
        license_email=settings.keygate_license_email,
    )


def build_secret_store(settings: Settings) -> Any:
    if settings.integrations_mode == "fake":
        return build_integration_stack(settings).secret_store
    if settings.secret_store == "docker":
        return DockerSecretStore()
    if settings.secret_store == "local":
        return LocalFileSecretStore(settings.secret_store_path)
    return MemorySecretStore()


def build_medusa_adapter(settings: Settings) -> Any:
    """To talk with the tenants from a service without access to Docker."""
    if settings.integrations_mode == "fake":
        return build_integration_stack(settings).medusa
    return MedusaAdapter(settings, DockerRuntime(build_secret_store(settings)))


def build_integration_stack(settings: Settings) -> Any:
    if settings.integrations_mode == "fake":
        return _cached_fake_stack(
            settings.fake_failure_step,
            settings.fake_latency_seconds,
        )

    secret_store = build_secret_store(settings)
    keygate = build_keygate_adapter(settings)
    convoy = ConvoyAdapter(
        base_url=settings.convoy_base_url,
        token=_secret_token(settings.convoy_personal_token),
        organisation_id=settings.convoy_organisation_id,
        retry_policy={
            "type": settings.convoy_retry_type,
            "duration": settings.convoy_retry_duration_seconds,
            "retry_count": settings.convoy_retry_count,
        },
    )
    n8n = N8nAdapter(
        base_url=settings.n8n_base_url,
        token=_secret_token(settings.n8n_api_key),
        template_dir=settings.n8n_template_dir,
    )
    postgres_admin = PostgresAdmin(
        settings.tenants_admin_database_url or "", secret_store
    )
    docker_runtime = DockerRuntime(secret_store)
    medusa = MedusaAdapter(settings, docker_runtime)
    health_probe = HttpHealthProbe(settings, medusa)
    return IntegrationStack(
        keygate=keygate,
        convoy=convoy,
        n8n=n8n,
        postgres_admin=postgres_admin,
        docker_runtime=docker_runtime,
        medusa=medusa,
        secret_store=secret_store,
        health_probe=health_probe,
        traefik=build_route_writer(settings),
        novu=build_novu_adapter(settings),
    )
