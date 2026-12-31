"""Model registry used by Alembic and tests."""

from admin_api.domain.activity import OperatorActivity
from admin_api.domain.channel_changes import ChannelChange
from admin_api.domain.connections import ChannelConnection
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.licensing import (
    LicenseAuditLog,
    LicenseOperation,
    LicenseOperationStep,
)
from admin_api.domain.notifications import NotificationCredentialAudit, NotificationTenant
from admin_api.domain.operators import Operator, OperatorRecoveryCode, OperatorSession
from admin_api.domain.provisioning import (
    ProvisioningAttempt,
    ProvisioningStep,
    SecretReference,
    TenantHealthCheck,
    TenantResource,
)
from admin_api.domain.tenant import Tenant, TenantChannel

__all__ = [
    "ChannelChange",
    "ChannelConnection",
    "ChannelSourceConfig",
    "LicenseAuditLog",
    "LicenseOperation",
    "LicenseOperationStep",
    "NotificationCredentialAudit",
    "NotificationTenant",
    "Operator",
    "OperatorActivity",
    "OperatorRecoveryCode",
    "OperatorSession",
    "ProvisioningAttempt",
    "ProvisioningStep",
    "SecretReference",
    "SourceConfigStatus",
    "Tenant",
    "TenantChannel",
    "TenantHealthCheck",
    "TenantResource",
]
