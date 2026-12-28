"""Second factor: time-based codes (RFC 6238) and single-use recovery codes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import quote, urlencode

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from admin_api.core.config import Settings
from admin_api.core.errors import ServiceUnavailableError

ISSUER = "Caucio Admin"
DIGITS = 6
PERIOD_SECONDS = 30
RECOVERY_CODES = 10


def generate_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def matching_step(
    secret: str, code: str, *, last_step: int | None, now: float | None = None
) -> int | None:
    """The period of a valid code, to store it: a code works only once."""
    if not re.fullmatch(rf"[0-9]{{{DIGITS}}}", code):
        return None
    current = int((time.time() if now is None else now) // PERIOD_SECONDS)
    for step in (current, current - 1, current + 1):
        if hmac.compare_digest(code_at(secret, step), code):
            return step if last_step is None or step > last_step else None
    return None


def provisioning_uri(secret: str, email: str) -> str:
    query = urlencode(
        {"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": PERIOD_SECONDS},
        quote_via=quote,
    )
    return f"otpauth://totp/{quote(f'{ISSUER}:{email}')}?{query}"


def _cipher(settings: Settings) -> MultiFernet:
    keys = settings.operator_mfa_keys
    if not keys:
        raise ServiceUnavailableError("OPERATOR_MFA_ENCRYPTION_KEY is not configured")
    return MultiFernet([Fernet(key) for key in keys])


def encrypt_secret(secret: str, settings: Settings) -> str:
    return _cipher(settings).encrypt(secret.encode()).decode()


def decrypt_secret(encrypted: str, settings: Settings) -> str:
    try:
        return _cipher(settings).decrypt(encrypted.encode()).decode()
    except InvalidToken as exc:
        raise ServiceUnavailableError(
            "OPERATOR_MFA_ENCRYPTION_KEY does not decrypt the stored second factor"
        ) from exc


def generate_recovery_codes() -> list[str]:
    codes = (
        base64.b32encode(secrets.token_bytes(10)).decode().lower() for _ in range(RECOVERY_CODES)
    )
    return ["-".join(code[i : i + 4] for i in range(0, 16, 4)) for code in codes]


def hash_recovery_code(code: str) -> str:
    """They are random, so a plain hash is enough. Dashes, spaces and case do not matter."""
    return hashlib.sha256(re.sub(r"[\s-]", "", code).lower().encode()).hexdigest()
