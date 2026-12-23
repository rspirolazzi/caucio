from __future__ import annotations

from enum import Enum


class Channel(str, Enum):
    PEDIDOSYA = "pedidosya"
    RAPPI = "rappi"
    MERCADO_LIBRE = "mercado_libre"
    GLOVO = "glovo"
    UBER_EATS = "uber_eats"
    CABIFY = "cabify"


class CredentialStatus(str, Enum):
    PENDING_CREDENTIALS = "pending_credentials"
    CONFIGURED = "configured"


CHANNELS: tuple[Channel, ...] = tuple(Channel)
