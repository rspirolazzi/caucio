from __future__ import annotations

from celery import Celery

from admin_api.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "admin_api",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=[
        "admin_api.workers.provisioning_tasks",
        "admin_api.workers.ingestion_tasks",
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
        "admin_api.sync_ingress_routes": {"queue": "provisioning"},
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
    },
)
