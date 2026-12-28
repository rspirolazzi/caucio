from __future__ import annotations

import base64
import time

import pytest
from cryptography.fernet import Fernet

from admin_api.core.config import get_settings
from admin_api.core.errors import ServiceUnavailableError
from admin_api.services.operators import passwords, totp

# RFC 6238, appendix B. Its codes have eight digits; these are the last six.
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()
RFC_CODES = {
    59: "287082",
    1111111109: "081804",
    1111111111: "050471",
    1234567890: "005924",
    2000000000: "279037",
    20000000000: "353130",
}


def with_keys(*keys: str):
    return get_settings().model_copy(
        update={"operator_mfa_encryption_key": type(get_settings().dev_bearer_token)(",".join(keys))}
    )


async def test_passwords() -> None:
    first, second = await passwords.hash_password("ñandú-123"), await passwords.hash_password("ñandú-123")
    assert first != second and "ñandú" not in first and len(first) <= 255
    assert first.startswith("scrypt$65536$8$2$")
    assert await passwords.verify_password("ñandú-123", first)
    assert not await passwords.verify_password("nandu-123", first)


def test_temporary_passwords_can_be_copied_by_a_person() -> None:
    generated = {passwords.generate_temporary_password() for _ in range(200)}
    assert len(generated) == 200
    assert not set("".join(generated)) & set("0O1lI5SB8")
    assert len(set(passwords.TEMPORARY_ALPHABET)) ** passwords.TEMPORARY_LENGTH > 2**80


@pytest.mark.parametrize(("moment", "code"), RFC_CODES.items())
def test_codes_of_the_standard(moment: int, code: str) -> None:
    assert totp.matching_step(RFC_SECRET, code, last_step=None, now=moment) == moment // 30


def test_a_code_works_one_period_around_and_only_once() -> None:
    now = 1_111_111_111
    step = now // 30
    for offset in (-1, 0, 1):
        code = totp.code_at(RFC_SECRET, step + offset)
        assert totp.matching_step(RFC_SECRET, code, last_step=None, now=now) == step + offset
    for offset in (-2, 2):
        code = totp.code_at(RFC_SECRET, step + offset)
        assert totp.matching_step(RFC_SECRET, code, last_step=None, now=now) is None
    code = totp.code_at(RFC_SECRET, step)
    assert totp.matching_step(RFC_SECRET, code, last_step=step, now=now) is None
    assert totp.matching_step(RFC_SECRET, code, last_step=step - 1, now=now) == step
    for wrong in ("", "12345", "1234567", "abcdef", "١٢٣٤٥٦"):
        assert totp.matching_step(RFC_SECRET, wrong, last_step=None) is None


def test_the_secret_is_random_and_the_address_names_the_account() -> None:
    secret = totp.generate_secret()
    assert secret != totp.generate_secret() and len(base64.b32decode(secret)) == 20
    uri = totp.provisioning_uri(secret, "ana+1@example.com")
    assert uri.startswith("otpauth://totp/Caucio%20Admin%3Aana%2B1%40example.com?")
    assert f"secret={secret}" in uri and "issuer=Caucio%20Admin" in uri
    assert totp.matching_step(secret, totp.code_at(secret, int(time.time() // 30)), last_step=None)


def test_the_stored_secret_is_encrypted_and_the_key_can_rotate() -> None:
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    stored = totp.encrypt_secret(RFC_SECRET, with_keys(old))
    assert RFC_SECRET not in stored
    assert totp.decrypt_secret(stored, with_keys(new, old)) == RFC_SECRET
    renewed = totp.encrypt_secret(RFC_SECRET, with_keys(new, old))
    assert totp.decrypt_secret(renewed, with_keys(new)) == RFC_SECRET
    with pytest.raises(ServiceUnavailableError, match="does not decrypt"):
        totp.decrypt_secret(stored, with_keys(new))
    with pytest.raises(ServiceUnavailableError, match="not configured"):
        totp.encrypt_secret(RFC_SECRET, with_keys(""))


def test_recovery_codes() -> None:
    codes = totp.generate_recovery_codes()
    assert len(set(codes)) == 10
    assert all(len(code.replace("-", "")) == 16 for code in codes)  # 80 bits in base32
    typed = codes[0].upper().replace("-", " ")
    assert totp.hash_recovery_code(typed) == totp.hash_recovery_code(codes[0])
    assert len({totp.hash_recovery_code(code) for code in codes}) == 10
