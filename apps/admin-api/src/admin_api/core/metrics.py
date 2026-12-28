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
NOTIFICATION_ATTEMPTS = Counter(
    "admin_api_notification_attempts_total",
    "Notification attempts by channel and outcome: accepted or not by Novu, and its result",
    ["channel", "outcome"],
    registry=REGISTRY,
)
NOTIFICATION_LATENCY = Histogram(
    "admin_api_notification_latency_seconds",
    "Time from the event until Novu accepted its first attempt",
    ["channel"],
    buckets=(0.25, 0.5, 1, 2, 5, 10, 30, 60, 300, 3600, 86400),
    registry=REGISTRY,
)

LICENSE_OPERATION_DURATION = Histogram(
    "admin_api_license_operation_duration_seconds",
    "Duration of each run of a suspension or reactivation. Its count is the number of runs",
    ["action", "outcome"],
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300),
    registry=REGISTRY,
)

CHANNEL_CHANGE_DURATION = Histogram(
    "admin_api_channel_change_duration_seconds",
    "Duration of each run of a change of channel. Its count is the number of runs",
    ["action", "outcome"],
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300),
    registry=REGISTRY,
)
OPERATOR_LOGINS = Counter(
    "admin_api_operator_logins_total",
    "Attempts to enter the admin panel by outcome: succeeded, setup or rejected",
    ["outcome"],
    registry=REGISTRY,
)
OPERATOR_LOCKS = Counter(
    "admin_api_operator_locks_total",
    "Accounts of operators locked after too many failed attempts",
    registry=REGISTRY,
)


def metrics_output() -> bytes:
    return generate_latest(REGISTRY)
