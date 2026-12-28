from __future__ import annotations

import json
import uuid

import httpx
import pytest
import respx
from sqlalchemy import select

from admin_api.domain.provisioning import CleanupStatus, SecretReference
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.keygate import KeygateAdapter
from admin_api.services.provisioning.intake import create_retry_attempt
from admin_api.services.provisioning.orchestrator import ProvisioningFailed
from admin_api.services.provisioning.rollback import cleanup_attempt
from tests.contract.test_license_suspend import audit
from tests.helpers import ADMIN_HEADERS, OPERATOR, intake_tenant, run_attempt

URL = "http://keygate.test/api/v1/admin"
MERCHANT = "admin@cliente-demo.example"
OPERATOR_EMAIL = "licencias@operador.example"


@pytest.fixture
def requests_to_keygate():
    """A Keygate that keeps its licenses. Yields the bodies that create them."""
    created: list[dict] = []
    licenses: list[dict] = []

    def issue(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        created.append(body)
        number = len(created)
        licenses.append(
            {"id": f"lic-{number}", "license_key": f"KG-SECRET-{number}", "status": "active"}
        )
        return httpx.Response(201, json={"data": licenses[-1]})

    def revoke(request: httpx.Request, number: str) -> httpx.Response:
        licenses[int(number) - 1]["status"] = "revoked"
        return httpx.Response(200, json={"data": {}})

    plans = [
        {
            "id": f"id-{code}", "slug": f"plan-{code}", "active": True,
            "entitlements": [{"feature": "max_sources", "value": limit}],
        }
        for code, limit in (("starter", "2"), ("pro", "5"))
    ]
    with respx.mock:
        respx.get(f"{URL}/plans").respond(200, json={"data": {"plans": plans}})
        respx.get(f"{URL}/licenses").mock(
            side_effect=lambda _: httpx.Response(200, json={"data": {"licenses": licenses}})
        )
        respx.post(f"{URL}/licenses").mock(side_effect=issue)
        respx.post(url__regex=rf"{URL}/licenses/lic-(?P<number>\d+)/revoke").mock(
            side_effect=revoke
        )
        yield created


@pytest.fixture
def stack(fake_stack, requests_to_keygate):
    """The real Keygate adapter. The other services are simulated."""
    fake_stack.keygate = KeygateAdapter(
        base_url="http://keygate.test", token="t", product_id="prod", license_email=OPERATOR_EMAIL
    )
    return fake_stack


def summary(entries) -> list[tuple]:
    return [(e.action.value, e.outcome.value, e.actor, e.details) for e in entries]


@pytest.mark.parametrize("plan", ["starter", "pro"])
async def test_license_of_the_chosen_plan(
    db_session, stack, settings, client, requests_to_keygate, capsys, plan
) -> None:
    result = await intake_tenant(db_session, stack=stack, plan_code=plan)
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=stack, settings=settings
    )
    [body] = requests_to_keygate
    assert body["plan_id"] == f"id-{plan}"
    assert body["external_customer_id"] == str(result.tenant.id)
    # Keygate sends the key to this address, which also opens its portal.
    assert body["email"] == OPERATOR_EMAIL
    assert MERCHANT not in json.dumps(body)

    entries = await audit(db_session, result.tenant.id, issuing=True)
    assert summary(entries) == [("issue", "succeeded", OPERATOR.subject, {"to_plan": plan})]

    # The key is only in the secret store.
    reference = await db_session.scalar(
        select(SecretReference).where(SecretReference.secret_name == "keygate_license_key")
    )
    assert await stack.secret_store.read(reference.store_reference) == "KG-SECRET-1"
    base = f"/admin/tenants/{result.tenant.id}"
    shown = [
        (await client.get(path, headers=ADMIN_HEADERS)).text
        for path in (base, f"{base}/provisioning-attempts/{result.attempt.id}")
    ]
    assert result.tenant.slug in shown[0]
    output = capsys.readouterr()
    assert "provisioning_step_succeeded" in output.out + output.err
    assert "KG-SECRET" not in "".join([*shown, output.out, output.err])


async def test_a_retry_does_not_reuse_the_revoked_license(
    db_session, stack, settings, requests_to_keygate
) -> None:
    result = await intake_tenant(db_session, stack=stack)
    stack.state.failures.add("convoy_project")
    with pytest.raises(ProvisioningFailed):
        await run_attempt(
            db_session, attempt_id=result.attempt.id, stack=stack, settings=settings
        )
    assert await cleanup_attempt(db_session, attempt_id=result.attempt.id, stack=stack)

    stack.state.failures.clear()
    retry = await create_retry_attempt(
        db_session, result.tenant.id, str(uuid.uuid4()), OPERATOR
    )
    await run_attempt(db_session, attempt_id=retry.attempt.id, stack=stack, settings=settings)
    await db_session.refresh(result.tenant)
    assert result.tenant.status == TenantStatus.ACTIVE
    assert len(requests_to_keygate) == 2
    issued = ("issue", "succeeded", OPERATOR.subject, {"to_plan": "starter"})
    assert summary(await audit(db_session, result.tenant.id, issuing=True)) == [
        issued, ("revoke", "succeeded", OPERATOR.subject, {}), issued,
    ]


async def test_failures_are_audited(db_session, stack, settings, monkeypatch) -> None:
    result = await intake_tenant(db_session, stack=stack)
    with monkeypatch.context() as patch:
        patch.setattr(stack.keygate, "license_email", "")
        with pytest.raises(ProvisioningFailed):
            await run_attempt(
                db_session, attempt_id=result.attempt.id, stack=stack, settings=settings
            )
    assert await cleanup_attempt(db_session, attempt_id=result.attempt.id, stack=stack)

    # The second attempt issues it, and Keygate is down when it has to revoke it.
    retry = await create_retry_attempt(
        db_session, result.tenant.id, str(uuid.uuid4()), OPERATOR
    )
    stack.state.failures.add("convoy_project")
    with pytest.raises(ProvisioningFailed):
        await run_attempt(
            db_session, attempt_id=retry.attempt.id, stack=stack, settings=settings
        )
    with monkeypatch.context() as patch:
        patch.setattr(stack.keygate, "base_url", "")
        assert not await cleanup_attempt(db_session, attempt_id=retry.attempt.id, stack=stack)
    retry.attempt.cleanup_status = CleanupStatus.PENDING
    assert await cleanup_attempt(db_session, attempt_id=retry.attempt.id, stack=stack)

    operator = OPERATOR.subject
    assert summary(await audit(db_session, result.tenant.id, issuing=True)) == [
        (
            "issue", "failed", operator,
            {"to_plan": "starter", "error_code": "KEYGATE_CONFIG_MISSING"},
        ),
        ("issue", "succeeded", operator, {"to_plan": "starter"}),
        ("revoke", "failed", operator, {"error_code": "KEYGATE_UNAVAILABLE"}),
        ("revoke", "succeeded", operator, {}),
    ]
