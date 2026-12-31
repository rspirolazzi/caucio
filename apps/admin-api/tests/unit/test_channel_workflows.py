"""The workflows of the real formats, as they are created in n8n."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid

import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.n8n import N8nAdapter
from admin_api.integrations.protocols import ExternalRef, IntegrationError, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import (
    PEDIDOSYA_FORMAT,
    RAPPI_FORMAT,
    TEST_FORMAT,
    get_channel_profile,
)
from tests.node_helpers import ROOT, run_code_node

N8N = ROOT / "automation" / "n8n"
REAL = [(Channel.RAPPI, RAPPI_FORMAT), (Channel.PEDIDOSYA, PEDIDOSYA_FORMAT)]
ALL = [*REAL, *((channel, TEST_FORMAT) for channel in Channel)]
SECRET = "endpoint-secret"
SLUG = "cliente-demo"
# It would break the code if it were only pasted.
ODD_STORE = 'n"b\\e`t${1}\u2028z'


def settings_of(channel: Channel) -> dict:
    return json.loads((N8N / "channels" / channel.value / "settings.json").read_text("utf-8"))


async def create(channel: Channel, version: str, *, templates=N8N / "templates", **connection):
    ctx = ProvisioningContext(
        tenant_id=uuid.uuid4(), attempt_id=uuid.uuid4(), slug=SLUG, tenant_name="C",
        country_code="AR", plan_code="pro", channels=(channel,), platform_domain="localhost",
    )
    with respx.mock(base_url="http://n8n.test/api/v1") as mock:
        mock.get("/workflows").respond(200, json={"data": []})
        created = mock.post("/workflows").respond(200, json={"id": "w1"})
        mock.post("/workflows/w1/activate").respond(200, json={})
        adapter = N8nAdapter(base_url="http://n8n.test", token="k", template_dir=str(templates))
        values = {**settings_of(channel), **connection} if version != TEST_FORMAT else {}
        ref = await adapter.ensure_workflow(
            channel,
            ctx,
            profile=get_channel_profile(channel, version),
            credential_ref=ExternalRef("credential-1"),
            parameters={
                "convoy_endpoint_secret": SECRET,
                "connection": json.dumps(
                    {key: values.get(key) for key in
                     ("store_id", "chain_id", "currency", "answer_minutes")}
                ),
            },
        )
        return json.loads(created.calls.last.request.content), ref


def normalize(workflow: dict, notice: dict) -> dict:
    return run_code_node(workflow, "Normalize order", {"body": notice})[0]["json"]


def fixture(channel: Channel, name: str) -> dict:
    path = N8N / "channels" / channel.value / "fixtures" / f"{name}.json"
    return json.loads(path.read_text("utf-8"))


@pytest.mark.parametrize(("channel", "version"), REAL)
async def test_the_translator_works_inside_the_workflow(channel, version) -> None:
    workflow, ref = await create(channel, version)
    published = fixture(channel, "published-order")
    result = normalize(workflow, published["notice"])
    assert result == {"valid": True, "order": published["expected"]}
    assert ref.metadata["mapping_version"] == version
    text = json.dumps(workflow)
    assert "__" not in text.replace("__dirname", "")
    # The token of Medusa is only a reference, and the credentials of the channel never get here.
    upsert = next(node for node in workflow["nodes"] if node["name"] == "Upsert Medusa")
    assert upsert["credentials"]["httpHeaderAuth"]["id"] == "credential-1"
    assert "client_secret" not in text


@pytest.mark.parametrize(("channel", "version"), REAL)
async def test_the_states_of_the_examples_are_the_ones_of_the_platform(channel, version) -> None:
    assert settings_of(channel)["status_map"] == get_channel_profile(channel, version).status_map


async def test_the_connection_is_only_data() -> None:
    workflow, _ = await create(Channel.PEDIDOSYA, PEDIDOSYA_FORMAT, store_id=ODD_STORE)
    notice = fixture(Channel.PEDIDOSYA, "published-order")["notice"]
    foreign = normalize(workflow, notice)
    assert (foreign["valid"], foreign["foreign_store"]) == (False, True)
    notice["client"]["store_id"] = ODD_STORE
    assert normalize(workflow, notice)["valid"] is True


async def test_an_order_of_another_store_answers_403() -> None:
    workflow, _ = await create(Channel.PEDIDOSYA, PEDIDOSYA_FORMAT)
    answer = next(node for node in workflow["nodes"] if node["name"] == "Respond 422")
    assert answer["parameters"]["options"]["responseCode"] == (
        "={{ $json.foreign_store ? 403 : 422 }}"
    )
    refused = workflow["connections"]["IF order valid"]["main"][1]
    assert [item["node"] for item in refused] == ["Respond 422"]


@pytest.mark.parametrize(("channel", "version"), REAL)
async def test_the_checks_are_the_ones_of_the_test_format(channel, version) -> None:
    """Tenant and signature go first, and only a valid order reaches Medusa."""
    real, _ = await create(channel, version)
    tested, _ = await create(channel, TEST_FORMAT)
    assert real["connections"] == tested["connections"]
    changed = {"Normalize order", "Respond 422"}
    assert [node for node in real["nodes"] if node["name"] not in changed] == [
        node for node in tested["nodes"] if node["name"] not in changed
    ]


def sign(body: str) -> str:
    now = int(time.time())
    digest = hmac.new(SECRET.encode(), f"{now},{body}".encode(), hashlib.sha256).hexdigest()
    return f"t={now},v1={digest}"


@pytest.mark.parametrize(("channel", "version"), ALL)
async def test_the_signature_is_checked_over_the_original_text(channel, version) -> None:
    workflow, _ = await create(channel, version)
    # Convoy signs it without the spaces that are outside the texts.
    signed = r'{"a":"\u00f1 é, \n \"x\"","total":184.10,"quantity":2.0}'
    signature = sign(signed)

    def accepts(raw: str) -> bool:
        payload = {"body": json.loads(raw), "headers": {"x-convoy-signature": signature}}
        node = "Verify Convoy signature"
        return run_code_node(workflow, node, payload, raw_body=raw.encode())[0]["json"][
            "signature_valid"
        ]

    assert accepts(signed)
    assert accepts(signed.replace(',"', ',\r\n  "'))
    assert not accepts(signed.replace("184.10", "184.1"))
    assert not accepts(signed.replace("é, ", "é,"))


async def test_a_change_of_the_translator_is_another_version(tmp_path) -> None:
    folder = tmp_path / "channels" / "rappi"
    folder.mkdir(parents=True)
    templates = tmp_path / "templates"
    templates.mkdir()
    name = "rappi-v1.json"
    (templates / name).write_bytes((N8N / "templates" / name).read_bytes())
    with pytest.raises(IntegrationError, match="normalize.js"):
        await create(Channel.RAPPI, RAPPI_FORMAT, templates=templates)
    original = (N8N / "channels" / "rappi" / "normalize.js").read_bytes()
    versions = set()
    for content in (original, original + b"\n// other"):
        (folder / "normalize.js").write_bytes(content)
        _, ref = await create(Channel.RAPPI, RAPPI_FORMAT, templates=templates)
        versions.add(ref.metadata["template_version"])
    assert len(versions) == 2
