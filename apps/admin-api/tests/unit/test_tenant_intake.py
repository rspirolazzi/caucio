from __future__ import annotations

import pytest
from pydantic import ValidationError

from admin_api.core.errors import ConflictError, ErrorCode
from admin_api.integrations.fakes import build_fake_stack
from admin_api.schemas.tenants import TenantCreateRequest
from admin_api.services.provisioning.idempotency import is_valid_slug, request_hash, slugify
from admin_api.services.provisioning.intake import create_tenant
from tests.helpers import OPERATOR, intake_tenant


def request(**overrides) -> dict:
    payload = {
        "name": "Cliente Demo",
        "country_code": "AR",
        "plan_code": "starter",
        "channels": ["rappi"],
        "initial_users": [{"email": "admin@cliente-demo.example", "role": "admin"}],
    }
    payload.update(overrides)
    return payload


def test_slug_normalization_and_validation() -> None:
    assert slugify("Cliente Demo") == "cliente-demo"
    assert slugify("Café Ñandú") == "cafe-nandu"
    assert is_valid_slug("cliente-demo")
    assert not is_valid_slug("Cliente Demo")
    assert not is_valid_slug("ab")


def test_request_hash_is_stable() -> None:
    payload = request()
    assert request_hash(payload) == request_hash(dict(reversed(list(payload.items()))))


def test_rejects_more_than_three_initial_users() -> None:
    users = [
        {"email": f"user{index}@example.com", "role": "read"} for index in range(4)
    ]
    with pytest.raises(ValidationError):
        TenantCreateRequest(**request(initial_users=users))


def test_rejects_duplicate_channels_and_empty_channels() -> None:
    with pytest.raises(ValidationError):
        TenantCreateRequest(**request(channels=["rappi", "rappi"]))
    with pytest.raises(ValidationError):
        TenantCreateRequest(**request(channels=[]))


def test_rejects_invalid_role_and_duplicate_users() -> None:
    with pytest.raises(ValidationError):
        TenantCreateRequest(
            **request(initial_users=[{"email": "a@example.com", "role": "owner"}])
        )
    with pytest.raises(ValidationError):
        TenantCreateRequest(
            **request(
                initial_users=[
                    {"email": "a@example.com", "role": "admin"},
                    {"email": "A@example.com", "role": "read"},
                ]
            )
        )


def test_rejects_invalid_country() -> None:
    with pytest.raises(ValidationError):
        TenantCreateRequest(**request(country_code="US"))


@pytest.mark.asyncio
async def test_intake_replays_same_idempotency_key(db_session) -> None:
    first = await intake_tenant(db_session, idempotency_key="key-1")
    second = await create_tenant(
        db_session,
        TenantCreateRequest(**request()),
        "key-1",
        OPERATOR,
        build_fake_stack(),
    )
    assert second.replayed is True
    assert second.tenant.id == first.tenant.id
    assert second.attempt.id == first.attempt.id


@pytest.mark.asyncio
async def test_intake_rejects_reused_key_with_different_payload(db_session) -> None:
    await intake_tenant(db_session, idempotency_key="key-2")
    with pytest.raises(ConflictError) as exc:
        await intake_tenant(db_session, name="Otro Cliente", idempotency_key="key-2")
    assert exc.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED


@pytest.mark.asyncio
async def test_intake_rejects_duplicate_slug(db_session) -> None:
    await intake_tenant(db_session, name="Cliente Demo", idempotency_key="key-3")
    with pytest.raises(ConflictError) as exc:
        await intake_tenant(db_session, name="Cliente Demo", idempotency_key="key-4")
    assert exc.value.code == ErrorCode.TENANT_SLUG_CONFLICT
