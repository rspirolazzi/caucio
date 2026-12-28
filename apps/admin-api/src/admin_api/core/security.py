from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass

from admin_api.core.config import Settings
from admin_api.core.errors import UnauthorizedError
from admin_api.domain.operators import OperatorRole


@dataclass(frozen=True)
class OperatorPrincipal:
    """Who makes a request. `subject` is the email, and the author of what it changes."""

    subject: str
    role: OperatorRole
    operator_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None


def dev_principal(settings: Settings, token: str) -> OperatorPrincipal:
    expected = settings.dev_bearer_token
    if settings.auth_mode != "dev" or expected is None:
        raise UnauthorizedError("Bearer tokens are not accepted")
    if not hmac.compare_digest(token.encode(), expected.get_secret_value().encode()):
        raise UnauthorizedError("Invalid operator token")
    return OperatorPrincipal(subject="dev-operator", role=OperatorRole.ADMIN)
