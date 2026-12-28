from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import secrets
from concurrent.futures import ThreadPoolExecutor

SCRYPT_N = 2**16
SCRYPT_R = 8
SCRYPT_P = 2
MAX_MEMORY = 2**27

# Without the characters that look alike: a person copies these passwords.
TEMPORARY_ALPHABET = "abcdefghjkmnpqrstuvwxyzACDEFGHJKLMNPQRTUVWXYZ234679"
TEMPORARY_LENGTH = 16

# Each hash takes 64 MB and most of a second of CPU, so only two run at the same time.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="scrypt")

# Costs the same as a real one and no password matches it.
UNKNOWN_ACCOUNT_HASH = "$".join(
    ("scrypt", str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P))
    + tuple(base64.b64encode(bytes(size)).decode() for size in (16, 32))
)


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=MAX_MEMORY, dklen=32)


def _hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    encoded = (base64.b64encode(value).decode() for value in (salt, key))
    return "$".join(("scrypt", str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P), *encoded))


def _verify(password: str, stored: str) -> bool:
    _, n, r, p, salt, key = stored.split("$")
    derived = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(derived, base64.b64decode(key))


async def hash_password(password: str) -> str:
    return await asyncio.get_running_loop().run_in_executor(_executor, _hash, password)


async def verify_password(password: str, stored: str) -> bool:
    return await asyncio.get_running_loop().run_in_executor(_executor, _verify, password, stored)


def generate_temporary_password() -> str:
    return "".join(secrets.choice(TEMPORARY_ALPHABET) for _ in range(TEMPORARY_LENGTH))
