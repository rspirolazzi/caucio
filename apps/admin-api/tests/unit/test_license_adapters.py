from __future__ import annotations

import json

import docker
import httpx
import pytest
import respx

from admin_api.core.config import get_settings
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.factory import build_integration_stack
from admin_api.integrations.keygate import KeygateAdapter
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.n8n import N8nAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    IntegrationError,
    LicenseState,
    PlanInfo,
)

TOKEN = "secret-token"
URL = "http://service.test"
LICENSE = f"{URL}/api/v1/admin/licenses/l1"
PLANS = f"{URL}/api/v1/admin/plans"
ENDPOINT = f"{URL}/api/v1/projects/p1/endpoints/e1"
REF = ExternalRef("l1")
PROJECT = ExternalRef("p1")
MEDUSA = ExternalRef("medusa-backend-demo")
ACCESS = "http://medusa-backend-demo:9000/internal/access"


@pytest.fixture
def keygate() -> KeygateAdapter:
    return KeygateAdapter(base_url=URL, token=TOKEN, product_id="prod", license_email="o@x.test")


@pytest.fixture
def convoy() -> ConvoyAdapter:
    return ConvoyAdapter(base_url=URL, token=TOKEN)


@pytest.fixture
def n8n() -> N8nAdapter:
    return N8nAdapter(base_url=URL, token=TOKEN, template_dir="")


@pytest.fixture
def medusa() -> MedusaAdapter:
    return MedusaAdapter(get_settings(), docker_runtime=None)


def _plan(slug: str, limit: str | None = "2", active: bool = True) -> dict:
    entitlements = [{"feature": "other", "value": "9"}]
    if limit is not None:
        entitlements.append({"feature": "max_sources", "value_type": "int", "value": limit})
    return {"id": f"id-{slug}", "slug": slug, "active": active, "entitlements": entitlements}


def _license(status: str, *, usable: bool = False) -> dict:
    return {
        "data": {
            "id": "l1",
            "status": status,
            "key_usable": usable,
            "license_key": "KG-SECRET",
            "plan": _plan("plan-starter"),
        }
    }


# --- Keygate


@respx.mock
async def test_plans(keygate) -> None:
    plans = [
        _plan("plan-starter"),
        _plan("plan-bad", "many"),
        _plan("plan-none", None),
        _plan("plan-old", active=False),
    ]
    route = respx.get(PLANS).respond(200, json={"data": {"plans": plans}})
    assert await keygate.get_plan("starter") == PlanInfo("starter", "id-plan-starter", 2)
    assert route.calls.last.request.url.params["product_id"] == "prod"
    # Without a valid limit it is unknown, never unlimited.
    assert (await keygate.get_plan("bad")).max_sources is None
    assert (await keygate.get_plan("none")).max_sources is None
    # The product can have plans that are not of the platform.
    plans.append(_plan("enterprise"))
    route.respond(200, json={"data": {"plans": plans}})
    assert [(plan.code, plan.max_sources) for plan in await keygate.list_plans()] == [
        ("starter", 2), ("bad", None), ("none", None),
    ]
    for code in ("old", "missing"):
        with pytest.raises(IntegrationError) as exc:
            await keygate.get_plan(code)
        assert exc.value.code == "KEYGATE_PLAN_NOT_FOUND"


@respx.mock
async def test_license_state(keygate) -> None:
    route = respx.get(LICENSE).respond(200, json=_license("active", usable=True))
    state = await keygate.get_license(REF)
    assert state == LicenseState("active", "starter", 2, True)
    assert "KG-SECRET" not in repr(state)
    route.respond(404, json={"error": {"code": "NOT_FOUND"}})
    assert await keygate.get_license(REF) is None


@pytest.mark.parametrize(
    ("status", "calls"),
    [
        ("active", 1), ("trialing", 1), ("past_due", 1),
        ("suspended", 0), ("revoked", 0), ("expired", 0), ("canceled", 0),
    ],
)
@respx.mock
async def test_suspend_only_when_needed(keygate, status, calls) -> None:
    respx.get(LICENSE).respond(200, json=_license(status))
    route = respx.post(f"{LICENSE}/suspend").respond(200, json={"data": {"status": "suspended"}})
    await keygate.suspend_license(REF)
    assert route.call_count == calls


@pytest.mark.parametrize(
    ("status", "key_usable", "usable", "calls", "error"),
    [
        ("suspended", False, True, 1, None),
        ("active", True, True, 0, None),
        ("suspended", False, False, 1, "KEYGATE_LICENSE_NOT_USABLE"),
        # A retry finds it active, but it still cannot be used.
        ("active", False, False, 0, "KEYGATE_LICENSE_NOT_USABLE"),
        ("expired", False, False, 0, "KEYGATE_LICENSE_NOT_USABLE"),
        ("revoked", False, False, 0, "KEYGATE_LICENSE_REVOKED"),
    ],
)
@respx.mock
async def test_reinstate(keygate, status, key_usable, usable, calls, error) -> None:
    respx.get(LICENSE).respond(200, json=_license(status, usable=key_usable))
    route = respx.post(f"{LICENSE}/reinstate").respond(
        200, json={"data": {"status": "active", "usable": usable}}
    )
    if error is None:
        await keygate.reinstate_license(REF)
    else:
        with pytest.raises(IntegrationError) as exc:
            await keygate.reinstate_license(REF)
        assert exc.value.code == error
    assert route.call_count == calls


@respx.mock
async def test_change_plan(keygate) -> None:
    route = respx.post(f"{LICENSE}/change-plan").respond(200, json={"data": {}})
    await keygate.change_plan(REF, PlanInfo("pro", "id-pro", 5))
    assert json.loads(route.calls.last.request.content) == {"plan_id": "id-pro"}


@pytest.mark.parametrize("action", ["suspend_license", "reinstate_license", "change_plan"])
@respx.mock
async def test_keygate_errors(keygate, action) -> None:
    arguments = (PlanInfo("pro", "id-pro", 5),) if action == "change_plan" else ()
    call = getattr(keygate, action)
    for method in (respx.get(LICENSE), respx.post(f"{LICENSE}/change-plan")):
        method.respond(404, json={"error": {"message": "KG-SECRET"}})
    with pytest.raises(IntegrationError) as exc:
        await call(REF, *arguments)
    assert exc.value.code == "KEYGATE_LICENSE_NOT_FOUND"
    for method in (respx.get(LICENSE), respx.post(f"{LICENSE}/change-plan")):
        method.mock(side_effect=httpx.ConnectError(f"{TOKEN} KG-SECRET"))
    with pytest.raises(IntegrationError) as exc:
        await call(REF, *arguments)
    assert (exc.value.code, exc.value.transient) == ("KEYGATE_UNAVAILABLE", True)
    assert TOKEN not in str(exc.value) and "KG-SECRET" not in str(exc.value)


# --- Convoy


@pytest.mark.parametrize(
    ("action", "method", "current", "result", "calls"),
    [
        ("pause", "PUT", "active", "paused", 1),
        # Convoy toggles: a second pause would activate it.
        ("pause", "PUT", "paused", None, 0),
        ("pause", "PUT", "inactive", None, 0),
        ("activate", "POST", "paused", "active", 1),
        ("activate", "POST", "inactive", "active", 1),
        ("activate", "POST", "active", None, 0),
    ],
)
@respx.mock
async def test_endpoint_status_is_read_first(convoy, action, method, current, result, calls) -> None:
    respx.get(ENDPOINT).respond(200, json={"data": {"uid": "e1", "status": current}})
    route = respx.request(method, f"{ENDPOINT}/{action}").respond(
        202, json={"data": {"uid": "e1", "status": result}}
    )
    await getattr(convoy, f"{action}_endpoint")(PROJECT, "e1")
    assert route.call_count == calls


@respx.mock
async def test_convoy_errors(convoy) -> None:
    read = respx.get(ENDPOINT).respond(200, json={"data": {"status": "active"}})
    respx.put(f"{ENDPOINT}/pause").respond(202, json={"data": {"status": "active"}})
    with pytest.raises(IntegrationError) as exc:
        await convoy.pause_endpoint(PROJECT, "e1")
    assert exc.value.code == "CONVOY_ENDPOINT_NOT_CHANGED"
    read.respond(404, json={"message": TOKEN})
    with pytest.raises(IntegrationError) as exc:
        await convoy.pause_endpoint(PROJECT, "e1")
    assert exc.value.code == "CONVOY_ENDPOINT_NOT_FOUND"
    read.respond(400, json={"message": TOKEN})
    with pytest.raises(IntegrationError) as exc:
        await convoy.activate_endpoint(PROJECT, "e1")
    assert exc.value.code == "CONVOY_REQUEST_FAILED"
    assert TOKEN not in str(exc.value)


# --- n8n


@pytest.mark.parametrize("action", ["activate", "deactivate"])
@respx.mock
async def test_workflows(n8n, action) -> None:
    route = respx.post(f"{URL}/api/v1/workflows/w1/{action}").respond(200, json={"id": "w1"})
    call = getattr(n8n, f"{action}_workflow")
    await call(ExternalRef("w1"))
    assert route.calls.last.request.headers["X-N8N-API-KEY"] == TOKEN
    route.respond(404, json={"message": TOKEN})
    with pytest.raises(IntegrationError) as exc:
        await call(ExternalRef("w1"))
    assert exc.value.code == "N8N_REQUEST_FAILED"
    assert TOKEN not in str(exc.value)


# --- Medusa


@respx.mock
async def test_medusa_access(medusa) -> None:
    read = respx.get(ACCESS).respond(200, json={"suspended": True})
    write = respx.put(ACCESS).respond(200, json={"suspended": False})
    assert await medusa.is_suspended(MEDUSA, internal_token=TOKEN) is True
    await medusa.set_suspended(MEDUSA, False, internal_token=TOKEN)
    assert json.loads(write.calls.last.request.content) == {"suspended": False}
    for route in (read, write):
        assert route.calls.last.request.headers["X-Internal-Token"] == TOKEN


@pytest.mark.parametrize(("status", "transient"), [(401, False), (404, False), (503, True)])
@respx.mock
async def test_medusa_access_rejected(medusa, status, transient) -> None:
    respx.put(ACCESS).respond(status, json={"message": TOKEN})
    with pytest.raises(IntegrationError) as exc:
        await medusa.set_suspended(MEDUSA, True, internal_token=TOKEN)
    assert (exc.value.code, exc.value.transient) == ("MEDUSA_ACCESS_FAILED", transient)
    assert TOKEN not in str(exc.value)


@respx.mock
async def test_medusa_unreachable(medusa) -> None:
    respx.get(ACCESS).mock(side_effect=httpx.ConnectError(TOKEN))
    with pytest.raises(IntegrationError) as exc:
        await medusa.is_suspended(MEDUSA, internal_token=TOKEN)
    assert exc.value.code == "MEDUSA_UNAVAILABLE"
    assert TOKEN not in str(exc.value)


# --- Processes without Docker


@pytest.mark.parametrize("secret_store", ["local", "docker"])
async def test_the_stack_does_not_need_docker_until_it_is_used(monkeypatch, secret_store) -> None:
    def _no_docker() -> None:
        raise docker.errors.DockerException("no socket")

    monkeypatch.setattr(docker, "from_env", _no_docker)
    settings = get_settings().model_copy(
        update={"integrations_mode": "sandbox", "secret_store": secret_store}
    )
    stack = build_integration_stack(settings)
    with pytest.raises(IntegrationError) as exc:
        await stack.docker_runtime.remove_container("x")
    assert exc.value.code == "DOCKER_RUNTIME_ERROR"
