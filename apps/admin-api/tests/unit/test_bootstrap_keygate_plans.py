from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from admin_api.integrations.keygate import KeygateAdapter
from admin_api.integrations.protocols import IntegrationError
from admin_api.scripts.bootstrap_keygate_plans import bootstrap

URL = "http://keygate.test/api/v1/admin"


class Keygate:
    """The part of its API that the script uses, with memory between calls."""

    def __init__(self) -> None:
        self.plans: list[dict[str, Any]] = []
        self.writes = 0

    def add(self, slug: str, limit: str | None, *, active: bool = True) -> None:
        entitlements = [] if limit is None else [{"feature": "max_sources", "value": limit}]
        self.plans.append(
            {"id": f"id-{slug}", "slug": slug, "active": active, "entitlements": entitlements}
        )

    def limits(self) -> dict[str, list[str]]:
        return {p["slug"]: [e["value"] for e in p["entitlements"]] for p in self.plans}

    def create_plan(self, request: httpx.Request) -> httpx.Response:
        self.writes += 1
        body = json.loads(request.content)
        assert body["product_id"] == "prod"
        self.add(body["slug"], None)
        return httpx.Response(201, json={"data": self.plans[-1]})

    def create_entitlement(self, request: httpx.Request) -> httpx.Response:
        self.writes += 1
        body = json.loads(request.content)
        assert body["value_type"] == "int"
        plan = next(p for p in self.plans if p["id"] == body["plan_id"])
        plan["entitlements"].append({"feature": body["feature"], "value": body["value"]})
        return httpx.Response(201, json={"data": {}})


@pytest.fixture
def server():
    state = Keygate()
    with respx.mock:
        respx.get(f"{URL}/plans").mock(
            side_effect=lambda _: httpx.Response(200, json={"data": {"plans": state.plans}})
        )
        respx.post(f"{URL}/plans").mock(side_effect=state.create_plan)
        respx.post(f"{URL}/entitlements").mock(side_effect=state.create_entitlement)
        yield state


@pytest.fixture
def keygate() -> KeygateAdapter:
    return KeygateAdapter(base_url="http://keygate.test", token="t", product_id="prod")


async def test_creates_both_plans_once(server, keygate) -> None:
    assert await bootstrap(keygate) is True
    assert server.limits() == {"plan-starter": ["2"], "plan-pro": ["5"]}
    assert server.writes == 4
    assert await bootstrap(keygate) is True
    assert server.writes == 4


async def test_adds_only_what_is_missing(server, keygate) -> None:
    server.add("plan-starter", None)  # An earlier run stopped halfway.
    server.add("plan-pro", "9")  # Edited by the operator.
    assert await bootstrap(keygate) is True
    assert server.limits() == {"plan-starter": ["2"], "plan-pro": ["9"]}
    assert server.writes == 1


@pytest.mark.parametrize(("limit", "active"), [("5", False), ("many", True)])
async def test_reports_an_unusable_plan_without_changing_it(
    server, keygate, capsys, limit, active
) -> None:
    server.add("plan-starter", "2")
    server.add("plan-pro", limit, active=active)
    assert await bootstrap(keygate) is False
    assert server.writes == 0
    assert "plan-pro: " in capsys.readouterr().out


async def test_needs_the_product() -> None:
    with pytest.raises(IntegrationError) as error:
        await bootstrap(KeygateAdapter(base_url="http://keygate.test", token="t"))
    assert error.value.code == "KEYGATE_CONFIG_MISSING"
