from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

REGISTRY = CollectorRegistry()

PROVISIONING_ATTEMPTS = Counter(
    "admin_api_provisioning_attempts_total",
    "Provisioning attempts by terminal outcome",
    ["status"],
    registry=REGISTRY,
)
PROVISIONING_STEP_DURATION = Histogram(
    "admin_api_provisioning_step_duration_seconds",
    "Provisioning step duration",
    ["step"],
    registry=REGISTRY,
)
PROVISIONING_FAILURES = Counter(
    "admin_api_provisioning_failures_total",
    "Provisioning step failures",
    ["step"],
    registry=REGISTRY,
)
CLEANUP_ATTEMPTS = Counter(
    "admin_api_cleanup_attempts_total",
    "Cleanup attempts by outcome",
    ["status"],
    registry=REGISTRY,
)


def metrics_output() -> bytes:
    return generate_latest(REGISTRY)
