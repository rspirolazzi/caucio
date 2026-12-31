from __future__ import annotations

from typing import Any

from celery import Celery
from celery.signals import worker_ready

from admin_api.core.config import get_settings
from admin_api.core.logging import get_logger
from admin_api.integrations.traefik import build_route_writer

logger = get_logger(__name__)
settings = get_settings()

celery_app = Celery(
    "admin_api",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=[
        "admin_api.workers.provisioning_tasks",
        "admin_api.workers.ingestion_tasks",
        "admin_api.workers.notification_tasks",
        "admin_api.workers.license_tasks",
        "admin_api.workers.channel_tasks",
    ],
)
celery_app.conf.update(
    task_default_queue="provisioning",
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    beat_schedule_filename="/tmp/celerybeat-schedule",
    task_routes={
        "admin_api.provision_tenant": {"queue": "provisioning"},
        "admin_api.cleanup_tenant": {"queue": "provisioning"},
        "admin_api.recover_stale_attempts": {"queue": "provisioning"},
        "admin_api.reconcile_ingestion_tenants": {"queue": "provisioning"},
        "admin_api.enable_notifications": {"queue": "provisioning"},
        "admin_api.report_ingestion_failures": {"queue": "provisioning"},
        # Its own queue and worker: these cannot wait behind a provisioning.
        "admin_api.run_license_operation": {"queue": "licensing"},
        "admin_api.recover_license_operations": {"queue": "licensing"},
        "admin_api.sync_ingress_routes": {"queue": "licensing"},
        "admin_api.run_channel_change": {"queue": "licensing"},
        "admin_api.recover_channel_changes": {"queue": "licensing"},
        # Also its own: it waits for the channels, and a suspension cannot wait for them.
        "admin_api.reconcile_channel_orders": {"queue": "channels"},
    },
    beat_schedule={
        "recover-stale-provisioning-attempts": {
            "task": "admin_api.recover_stale_attempts",
            "schedule": 300.0,
        },
        "reconcile-ingestion-tenants": {
            "task": "admin_api.reconcile_ingestion_tenants",
            "schedule": 3600.0,
        },
        "recover-license-operations": {
            "task": "admin_api.recover_license_operations",
            "schedule": 60.0,
            "options": {"expires": 55},
        },
        "recover-channel-changes": {
            "task": "admin_api.recover_channel_changes",
            "schedule": 60.0,
            "options": {"expires": 55},
        },
        "reconcile-orders-of-rappi": {
            "task": "admin_api.reconcile_channel_orders",
            "schedule": 60.0,
            "args": ("rappi",),
            "options": {"expires": 55},
        },
        "reconcile-orders-of-pedidosya": {
            "task": "admin_api.reconcile_channel_orders",
            "schedule": 120.0,
            "args": ("pedidosya",),
            "options": {"expires": 115},
        },
        "report-ingestion-failures": {
            "task": "admin_api.report_ingestion_failures",
            "schedule": 60.0,
            # A run that waited too long is dropped: the next one reports the same.
            "options": {"expires": 55},
        },
    },
)


@worker_ready.connect
def publish_admin_panel(**_: Any) -> None:
    """At startup, because the panel is needed before the first tenant exists."""
    if not settings.admin_panel_host or not settings.traefik_dynamic_dir:
        return
    try:
        build_route_writer(settings).write_admin_panel_route(
            host=settings.admin_panel_host,
            panel_url=settings.admin_panel_internal_url,
            api_url=settings.admin_api_internal_url,
        )
    except OSError:
        logger.exception("admin_panel_route_not_written")


@worker_ready.connect
def publish_user_panel(**_: Any) -> None:
    """Only the application. The route of each tenant is written with the tenant."""
    if not settings.user_panel_host or not settings.traefik_dynamic_dir:
        return
    try:
        build_route_writer(settings).write_user_panel_route(
            app_url=settings.user_panel_internal_url
        )
    except OSError:
        logger.exception("user_panel_route_not_written")


@worker_ready.connect
def publish_simulator(**_: Any) -> None:
    """The settings refuse these addresses in production, so there it is only removed."""
    if not settings.traefik_dynamic_dir:
        return
    url = settings.channel_sandbox_rappi_url or settings.channel_sandbox_pedidosya_url
    try:
        build_route_writer(settings).write_simulator_route(
            host=settings.simulator_host, simulator_url=url
        )
    except OSError:
        logger.exception("simulator_route_not_written")
