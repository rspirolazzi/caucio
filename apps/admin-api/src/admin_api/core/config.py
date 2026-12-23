from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "local"
    log_level: str = "INFO"

    database_url: str
    tenants_admin_database_url: str | None = None
    tenant_db_host: str = "postgres-tenants"
    tenant_db_port: int = 5432
    tenant_db_pgbouncer_host: str = "pgbouncer"
    tenant_db_pgbouncer_port: int = 6432

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    auth_mode: Literal["dev", "oidc"] = "dev"
    dev_bearer_token: SecretStr | None = None
    oidc_jwks_url: str | None = None
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_role_claim: str = "roles"
    platform_admin_role: str = "platform_admin"

    integrations_mode: Literal["fake", "sandbox", "production"] = "fake"
    secret_store: Literal["docker", "local", "memory"] = "memory"
    secret_store_path: str = "./secrets/local"
    fake_failure_step: str = ""
    fake_latency_seconds: float = 0.0

    keygate_base_url: str = ""
    keygate_api_token: SecretStr | None = None
    keygate_product_id: str = ""
    keygate_plan_id: str = ""
    convoy_base_url: str = ""
    convoy_api_token: SecretStr | None = None
    convoy_personal_api_key: SecretStr | None = None
    convoy_organisation_id: str = ""
    convoy_internal_url: str = "http://convoy:5005"
    convoy_retry_count: int = 5
    convoy_retry_duration_seconds: int = 30
    convoy_retry_type: str = "exponential"
    n8n_base_url: str = ""
    n8n_webhook_base_url: str = ""
    n8n_api_key: SecretStr | None = None
    medusa_base_url: str = ""
    medusa_admin_api_token: SecretStr | None = None
    medusa_internal_token_header: str = "X-Internal-Token"

    platform_domain: str = "localhost"
    webhooks_host: str = ""
    traefik_dynamic_dir: str = ""
    medusa_image: str = "medusa-tenant:local"
    platform_docker_network: str = "platform"
    redis_tenant_url_template: str = "redis://redis:6379/{db_index}"
    redis_db_index_min: int = 1
    redis_db_index_max: int = 15
    n8n_template_dir: str = "automation/n8n/templates"
    medusa_health_interval_seconds: float = 2.0
    medusa_health_timeout_seconds: float = 120.0
    provisioning_recovery_stale_seconds: int = 1800

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> Settings:
        if self.auth_mode == "dev" and self.dev_bearer_token is None:
            raise ValueError("DEV_BEARER_TOKEN is required when AUTH_MODE=dev")
        if self.auth_mode == "oidc":
            missing = [
                name
                for name, value in (
                    ("OIDC_JWKS_URL", self.oidc_jwks_url),
                    ("OIDC_ISSUER", self.oidc_issuer),
                    ("OIDC_AUDIENCE", self.oidc_audience),
                )
                if not value
            ]
            if missing:
                raise ValueError(f"Missing OIDC configuration: {', '.join(missing)}")
        return self

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def webhooks_public_base_url(self) -> str:
        host = self.webhooks_host or f"webhooks.{self.platform_domain}"
        return f"https://{host}"

    @property
    def n8n_webhook_base(self) -> str:
        return (self.n8n_webhook_base_url or f"https://n8n.{self.platform_domain}").rstrip("/")

    @property
    def convoy_personal_token(self) -> SecretStr | None:
        return self.convoy_personal_api_key or self.convoy_api_token


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
