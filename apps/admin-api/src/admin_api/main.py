from __future__ import annotations

from fastapi import Depends, FastAPI, Response

from admin_api.api.activity import OperatorResponseMiddleware, operation_name
from admin_api.api.deps import authorize_operator
from admin_api.api.internal.notifications import router as notifications_router
from admin_api.api.v1.admin_activity import router as admin_activity_router
from admin_api.api.v1.admin_channels import router as admin_channels_router
from admin_api.api.v1.admin_connections import router as admin_connections_router
from admin_api.api.v1.admin_licenses import router as admin_licenses_router
from admin_api.api.v1.admin_operators import router as admin_operators_router
from admin_api.api.v1.admin_order_states import router as admin_order_states_router
from admin_api.api.v1.admin_tenant_users import router as admin_tenant_users_router
from admin_api.api.v1.admin_tenants import router as admin_tenants_router
from admin_api.api.v1.admin_webhooks import router as admin_webhooks_router
from admin_api.api.v1.auth import router as auth_router
from admin_api.core.config import get_settings
from admin_api.core.errors import register_exception_handlers
from admin_api.core.logging import CorrelationIdMiddleware, configure_logging, get_logger
from admin_api.core.metrics import metrics_output

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)

app = FastAPI(
    title="Admin API",
    version="1.0.0",
    description=(
        "Control plane of the platform: tenants, licenses, channels, ingestion and operators."
    ),
    generate_unique_id_function=operation_name,
)
app.add_middleware(OperatorResponseMiddleware)
app.add_middleware(CorrelationIdMiddleware)
register_exception_handlers(app)
for router in (
    admin_tenants_router,
    admin_tenant_users_router,
    admin_webhooks_router,
    admin_order_states_router,
    admin_licenses_router,
    admin_channels_router,
    admin_connections_router,
    admin_operators_router,
    admin_activity_router,
):
    app.include_router(router, dependencies=[Depends(authorize_operator)])
app.include_router(auth_router)
app.include_router(notifications_router)


@app.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(content=metrics_output(), media_type="text/plain; version=0.0.4")
