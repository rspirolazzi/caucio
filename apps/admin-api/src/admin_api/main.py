from __future__ import annotations

from fastapi import FastAPI, Response

from admin_api.api.v1.admin_order_states import router as admin_order_states_router
from admin_api.api.v1.admin_tenants import router as admin_tenants_router
from admin_api.api.v1.admin_webhooks import router as admin_webhooks_router
from admin_api.core.config import get_settings
from admin_api.core.errors import register_exception_handlers
from admin_api.core.logging import CorrelationIdMiddleware, configure_logging, get_logger
from admin_api.core.metrics import metrics_output

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)

app = FastAPI(
    title="Admin Tenant Provisioning API",
    version="1.0.0",
    description=(
        "Control plane API for tenant provisioning, rollback and retry operations. "
        "The current contract covers creation and provisioning; update and tenant "
        "deletion are out of scope."
    ),
)
app.add_middleware(CorrelationIdMiddleware)
register_exception_handlers(app)
app.include_router(admin_tenants_router)
app.include_router(admin_webhooks_router)
app.include_router(admin_order_states_router)


@app.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(content=metrics_output(), media_type="text/plain; version=0.0.4")
