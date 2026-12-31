"""Entry point of `channel-gateway`, the service between the platform and the sales channels.

It uses the code and the image of the API in another process: a channel turns off the store of a
merchant that does not answer, so restarting the API must not affect it.
"""

from __future__ import annotations

from fastapi import FastAPI, Response

from admin_api.api.gateway import actions, webhooks
from admin_api.core.config import Settings, get_settings
from admin_api.core.errors import register_exception_handlers
from admin_api.core.logging import CorrelationIdMiddleware, configure_logging
from admin_api.core.metrics import metrics_output


def check_secret_store(settings: Settings) -> None:
    """The credentials are stored by another process, and this one has to read them."""
    shared = settings.secret_store == "local" or settings.integrations_mode == "fake"
    if settings.secret_store == "docker" or not shared:
        raise RuntimeError(
            f"channel-gateway cannot read the secrets with SECRET_STORE={settings.secret_store}"
        )


def create_app(settings: Settings) -> FastAPI:
    check_secret_store(settings)
    # Part of it is public, so it does not publish its documentation.
    app = FastAPI(title="Channel gateway", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CorrelationIdMiddleware)
    register_exception_handlers(app)
    app.include_router(webhooks.router)
    app.include_router(actions.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=metrics_output(), media_type="text/plain; version=0.0.4")

    return app


settings = get_settings()
configure_logging(settings.log_level)
app = create_app(settings)
