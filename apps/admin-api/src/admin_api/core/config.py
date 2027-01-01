from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _origin(address: str) -> str:
    url = urlsplit(address)
    return f"{url.scheme}://{url.netloc}".lower() if url.netloc else ""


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

    # `dev` also accepts a fixed bearer token, only with APP_ENV=local.
    auth_mode: Literal["session", "dev"] = "session"
    dev_bearer_token: SecretStr | None = None

    # Address of the admin panel as the operators see it, for example https://admin.example.com.
    admin_panel_base_url: str = ""
    admin_panel_host: str = ""
    # Fernet keys separated by commas. The first one encrypts; all of them decrypt.
    operator_mfa_encryption_key: SecretStr | None = None
    # As seen from Traefik.
    admin_panel_internal_url: str = "http://admin-panel:3000"
    admin_api_internal_url: str = "http://admin-fastapi:8000"

    integrations_mode: Literal["fake", "sandbox", "production"] = "fake"
    secret_store: Literal["docker", "local", "memory"] = "memory"
    secret_store_path: str = "./secrets/local"
    fake_failure_step: str = ""
    fake_latency_seconds: float = 0.0

    keygate_base_url: str = ""
    keygate_api_token: SecretStr | None = None
    keygate_product_id: str = ""
    keygate_license_email: str = ""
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

    # URL of the gateway as seen from the tenant containers.
    notifications_gateway_url: str = "http://admin-fastapi:8000/internal/notifications"
    novu_base_url: str = ""
    novu_public_api_url: str = ""
    novu_public_ws_url: str = ""
    # The WebSocket service as seen from Traefik.
    novu_ws_internal_url: str = "http://novu-ws:3002"
    novu_secret_key: SecretStr | None = None
    novu_application_identifier: str = ""
    novu_subscriber_tokens_enabled: bool = False
    platform_smtp_host: str = ""
    platform_smtp_port: int = 587
    platform_smtp_secure: bool = False
    platform_smtp_username: str = ""
    platform_smtp_password: SecretStr | None = None
    platform_smtp_from_email: str = ""
    platform_smtp_from_name: str = ""
    tracking_host: str = ""
    # Only when it is not https://{tracking_host}, for example without TLS in development.
    tracking_base_url: str = ""
    tracking_page_internal_url: str = "http://tracking-page:8080"
    user_panel_host: str = ""
    # Only when it is not https://{user_panel_host}. The tenants check the Origin against it.
    user_panel_base_url: str = ""
    user_panel_internal_url: str = "http://user-panel:8080"

    # URL of the channel gateway as seen from Traefik and from the tenant containers.
    channel_gateway_url: str = "http://channel-gateway:8000"
    # They replace the test environment of a channel with the simulator. Never in production.
    channel_sandbox_rappi_url: str = ""
    channel_sandbox_pedidosya_url: str = ""
    # Its page. Only published while one of them has a value.
    simulator_host: str = "simulator.localhost"
    # Minutes that the channel waits for an answer to a new order. 0 when it documents no limit.
    rappi_answer_minutes: int = Field(default=4, ge=0)
    pedidosya_answer_minutes: int = Field(default=0, ge=0)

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
    # The first start creates the whole schema: over a minute with a single CPU.
    medusa_health_timeout_seconds: float = 240.0
    provisioning_recovery_stale_seconds: int = 1800

    @model_validator(mode="after")
    def validate_operator_access(self) -> Settings:
        if self.auth_mode == "dev" and self.dev_bearer_token is None:
            raise ValueError("DEV_BEARER_TOKEN is required when AUTH_MODE=dev")
        try:
            for key in self.operator_mfa_keys:
                Fernet(key)
        except ValueError as exc:
            raise ValueError("OPERATOR_MFA_ENCRYPTION_KEY has an invalid key") from exc
        if self.is_local:
            return self
        if self.auth_mode == "dev":
            raise ValueError("AUTH_MODE=dev is only allowed with APP_ENV=local")
        if not self.admin_panel_uses_https:
            raise ValueError("ADMIN_PANEL_BASE_URL must be https unless APP_ENV=local")
        if not self.operator_mfa_keys:
            raise ValueError("OPERATOR_MFA_ENCRYPTION_KEY is required unless APP_ENV=local")
        # Without a host the panel is not published, so there is no address to check.
        if self.user_panel_origin and not self.user_panel_origin.startswith("https://"):
            raise ValueError("USER_PANEL_BASE_URL must be https unless APP_ENV=local")
        return self

    @model_validator(mode="after")
    def validate_channel_sandbox(self) -> Settings:
        if self.app_env.lower() != "production":
            return self
        for name in ("channel_sandbox_rappi_url", "channel_sandbox_pedidosya_url"):
            if getattr(self, name):
                raise ValueError(f"{name.upper()} is not allowed with APP_ENV=production")
        return self

    @property
    def is_local(self) -> bool:
        return self.app_env.lower() == "local"

    @property
    def operator_mfa_keys(self) -> list[str]:
        value = self.operator_mfa_encryption_key
        keys = value.get_secret_value().split(",") if value else []
        return [key.strip() for key in keys if key.strip()]

    @property
    def admin_panel_origin(self) -> str:
        """As the browser sends it in `Origin`. Empty when there is no panel."""
        return _origin(self.admin_panel_base_url)

    @property
    def admin_panel_uses_https(self) -> bool:
        return self.admin_panel_origin.startswith("https://")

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
    def tracking_public_base_url(self) -> str:
        """Empty while there is no tracking page: the messages then carry no link."""
        default = f"https://{self.tracking_host}" if self.tracking_host else ""
        return (self.tracking_base_url or default).rstrip("/")

    @property
    def inbox_enabled(self) -> bool:
        """The inbox of the tracking page needs the signed subscriber tokens of Novu."""
        return bool(
            self.novu_subscriber_tokens_enabled
            and self.novu_base_url
            and self.novu_application_identifier
            and self.tracking_host
        )

    @property
    def inbox_public_url(self) -> str:
        """Novu under the address of the page, so the browser never talks to another origin."""
        return f"{self.tracking_public_base_url}/novu" if self.inbox_enabled else ""

    @property
    def user_panel_origin(self) -> str:
        """Empty while the user panel is not published."""
        if not self.user_panel_host:
            return ""
        return _origin(self.user_panel_base_url or f"https://{self.user_panel_host}")

    @property
    def n8n_webhook_base(self) -> str:
        return (self.n8n_webhook_base_url or f"https://n8n.{self.platform_domain}").rstrip("/")

    @property
    def convoy_personal_token(self) -> SecretStr | None:
        return self.convoy_personal_api_key or self.convoy_api_token


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
