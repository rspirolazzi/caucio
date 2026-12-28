"""What the platform counts, without saying who or which tenant."""

from __future__ import annotations

import pytest

from admin_api.core.metrics import REGISTRY, metrics_output
from admin_api.services.operators.accounts import MAX_FAILED_ATTEMPTS
from tests.helpers import active_tenant, request_channel, run_channel_change
from tests.operator_helpers import code_for, create_account, log_in


def value(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0


def logins() -> dict[str, float]:
    outcomes = ("succeeded", "setup", "rejected")
    return {name: value("admin_api_operator_logins_total", outcome=name) for name in outcomes}


def grown(before: dict[str, float]) -> dict[str, float]:
    return {name: total - before[name] for name, total in logins().items() if total != before[name]}


async def test_logins_and_locks(client, session_factory) -> None:
    account = await create_account(session_factory)
    before, locks = logins(), value("admin_api_operator_locks_total")
    assert (await log_in(client, account, code_for(account.secret))).status_code == 200
    assert grown(before) == {"succeeded": 1}

    new = await create_account(session_factory, configured=False)
    assert (await log_in(client, new)).status_code == 200
    assert grown(before) == {"succeeded": 1, "setup": 1}

    # The attempts after the lock are rejected too, and do not lock it again.
    for _ in range(MAX_FAILED_ATTEMPTS + 2):
        assert (await log_in(client, account, password="wrong")).status_code == 401
    assert grown(before)["rejected"] == MAX_FAILED_ATTEMPTS + 2
    assert value("admin_api_operator_locks_total") == locks + 1
    assert account.email not in metrics_output().decode()


@pytest.mark.parametrize("failure", [None, "convoy_delete"])
async def test_changes_of_channel(
    db_session, client, engine, fake_stack, settings, failure: str | None
) -> None:
    outcome = "incomplete" if failure else "succeeded"
    name = "admin_api_channel_change_duration_seconds_count"
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=["rappi", "glovo"]
    )
    change = await request_channel(client, tenant, "remove", "glovo")
    before = value(name, action="remove", outcome=outcome)
    if failure:
        fake_stack.state.failures.add(failure)
    assert await run_channel_change(engine, change["id"], fake_stack, settings) == outcome
    assert value(name, action="remove", outcome=outcome) == before + 1
    assert tenant.slug not in metrics_output().decode()
