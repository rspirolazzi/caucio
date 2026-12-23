from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from typing import Any

SLUG_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")


def slugify(name: str) -> str:
    ascii_name = (
        unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) > 48:
        slug = slug[:48].rstrip("-")
    if len(slug) < 3:
        slug = f"{slug or 'tenant'}-{uuid.uuid4().hex[:8]}"
    return slug


def is_valid_slug(value: str) -> bool:
    return 3 <= len(value) <= 48 and bool(SLUG_RE.fullmatch(value))


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def request_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
