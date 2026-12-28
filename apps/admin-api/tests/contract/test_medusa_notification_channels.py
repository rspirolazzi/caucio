from __future__ import annotations

import json
import os
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.node_helpers import ROOT, TS_LOADER, _node, run_node_json
from tests.tenant_db import tenant_database

MEDUSA = ROOT / "apps" / "medusa-tenant" / "src"
ROUTES = MEDUSA / "api" / "internal" / "notifications" / "channels"
CONTRACT = yaml.safe_load(
    (
        ROOT / "specs/004-order-notifications/contracts/medusa-notifications.openapi.yaml"
    ).read_text("utf-8")
)
SECRET = "s3cr3t-value"
SMTP = {
    "host": "smtp.example.com", "port": 465, "username": "shop", "password": SECRET,
    "from_email": "shop@example.com", "from_name": "Shop",
}
FILES = {
    "list": "route.ts",
    "channel": "[channel]/route.ts",
    "credentials": "[channel]/credentials/route.ts",
    "test": "[channel]/test-message/route.ts",
}


def assert_schema(name: str, payload: dict) -> None:
    Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": CONTRACT["components"]}
    ).validate(payload)


class Gateway:
    """Records every call. `replies` overrides the answer of one 'METHOD kind'."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.replies: dict[str, tuple[int, dict]] = {}
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                gateway.calls.append({
                    "method": self.command, "path": self.path,
                    "token": self.headers["X-Notifications-Token"],
                    "body": json.loads(raw) if raw else None,
                })
                kind = "credentials" if "/credentials" in self.path else "deliveries"
                status, body = gateway.replies.get(f"{self.command} {kind}") or {
                    "PUT credentials": (
                        200,
                        {"channel": "email", "configured": True, "sender": "shop@example.com"},
                    ),
                    "DELETE credentials": (204, {}),
                    "POST deliveries": (202, {"transaction_id": "t"}),
                    "GET deliveries": (200, {"status": "delivered"}),
                }[f"{self.command} {kind}"]
                payload = b"" if status == 204 else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PUT = do_DELETE = _handle

            def log_message(self, *_args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/internal/notifications"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def gateway():
    server = Gateway()
    yield server
    server.server.shutdown()
    server.server.server_close()


class Tenant:
    """Runs the real route handlers of one tenant."""

    def __init__(self, connection, url: str, gateway: Gateway, name: str) -> None:
        self.connection, self.url, self.gateway, self.name = connection, url, gateway, name
        self.users: dict[str, str] = {}
        self.output = ""

    async def add_users(self) -> Tenant:
        for role in ("admin", "write", "read"):
            self.users[role] = str(
                await self.connection.fetchval(
                    "INSERT INTO panel_user (email, role, password_hash, must_change_password)"
                    " VALUES ($1, $2, 'x', false)"
                    " RETURNING id",
                    f"{role}@example.com",
                    role,
                )
            )
        return self

    def call(self, *requests: tuple, enabled: bool = True) -> list[tuple[int, dict | None]]:
        """Each request is (method, route, channel, body, actor[, internal token])."""
        items = [
            {
                "method": method, "file": (ROUTES / FILES[route]).as_uri(),
                "params": {"channel": channel}, "body": body,
                "headers": {
                    "x-internal-token": rest[0] if rest else "internal",
                    **({"x-actor-id": self.users.get(actor, actor)} if actor else {}),
                },
            }
            for method, route, channel, body, actor, *rest in requests
        ]
        script = f"""
const out = [];
for (const item of {json.dumps(items)}) {{
  const handler = (await import(item.file))[item.method];
  let status = 200, body = null;
  const res = {{ status(c) {{ status = c; return res; }}, json(b) {{ body = b; return res; }}, send() {{ return res; }} }};
  await handler({{ params: item.params, body: item.body ?? undefined, headers: item.headers, query: {{}} }}, res);
  out.push([status, body]);
}}
process.stdout.write("\\n" + JSON.stringify(out) + "\\n", () => process.exit(0));
"""
        environment = {
            **os.environ, "DATABASE_URL": self.url, "MEDUSA_INTERNAL_TOKEN": "internal",
            "NOTIFICATIONS_GATEWAY_URL": self.gateway.url if enabled else "",
            "NOTIFICATIONS_GATEWAY_TOKEN": f"token-{self.name}",
        }
        result = subprocess.run(
            [_node(), "--experimental-strip-types", "--input-type=module", "--import",
             TS_LOADER.as_uri(), "-e", script],
            capture_output=True, text=True, encoding="utf-8", timeout=60, env=environment,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        self.output += result.stdout + result.stderr
        return [tuple(item) for item in json.loads(result.stdout.strip().splitlines()[-1])]


@pytest.fixture
async def tenant(postgres_container, gateway):
    async with tenant_database(postgres_container) as (connection, url):
        yield await Tenant(connection, url, gateway, "a").add_users()


@pytest.mark.integration
async def test_only_admin(tenant, gateway) -> None:
    operations = [
        ("GET", "list", None, None),
        ("PATCH", "channel", "in_app", {"is_enabled": False}),
        ("PUT", "credentials", "email", SMTP),
        ("DELETE", "credentials", "email", None),
        ("POST", "test", "in_app", {"destination": "me"}),
    ]
    actors = ["write", "read", None, "not-a-uuid", str(uuid.uuid4())]
    results = tenant.call(
        *[(*operation, actor) for operation in operations for actor in actors],
        *[(*operation, "admin", "wrong") for operation in operations],
    )
    forbidden, unauthorized = results[: -len(operations)], results[-len(operations) :]
    assert {status for status, _ in forbidden} == {403}
    assert {status for status, _ in unauthorized} == {401}
    for _, body in results:
        assert_schema("Error", body)
    assert gateway.calls == []
    assert await tenant.connection.fetchval("SELECT count(*) FROM notification_event") == 0


@pytest.mark.integration
async def test_role_change_takes_effect_at_once(tenant) -> None:
    await tenant.connection.execute("UPDATE panel_user SET role = 'read' WHERE role = 'admin'")
    assert tenant.call(("GET", "list", None, None, "admin"))[0][0] == 403


@pytest.mark.integration
async def test_channel_lifecycle(tenant, gateway) -> None:
    results = tenant.call(
        ("GET", "list", None, None, "admin"),
        ("PATCH", "channel", "email", {"is_enabled": True}, "admin"),
        ("PUT", "credentials", "email", SMTP, "admin"),
        ("PATCH", "channel", "email", {"is_enabled": False}, "admin"),
        ("PUT", "credentials", "email", SMTP, "admin"),
        ("DELETE", "credentials", "email", None, "admin"),
        ("DELETE", "credentials", "email", None, "admin"),
        ("PUT", "credentials", "email", SMTP, "admin"),
    )
    assert [status for status, _ in results] == [200, 422, 200, 200, 200, 204, 204, 200]
    listed = results[0][1]["items"]
    for item in listed:
        assert_schema("Channel", item)
    assert [(i["channel"], i["is_configured"], i["is_enabled"]) for i in listed] == [
        ("in_app", True, True), ("email", False, False), ("sms", False, False),
        ("telegram", False, False),
    ]
    assert results[1][1]["code"] == "CHANNEL_NOT_CONFIGURED"
    enabled = [body["is_enabled"] for _, body in (results[2], results[3], results[4], results[7])]
    # A rotation keeps a disabled channel disabled; a new configuration enables it.
    assert enabled == [True, False, False, True]
    assert results[2][1]["sender"] == "shop@example.com"
    assert_schema("Channel", results[2][1])

    assert gateway.calls[0]["body"] == {"actor_id": tenant.users["admin"], "credentials": SMTP}
    deletion = next(call for call in gateway.calls if call["method"] == "DELETE")
    assert deletion["path"].endswith(f"/channels/email/credentials?actor_id={tenant.users['admin']}")

    row = await tenant.connection.fetchrow(
        "SELECT * FROM notification_channel WHERE channel = 'email'"
    )
    assert json.loads(row["config_public"]) == {"sender": "shop@example.com"}
    assert row["updated_by"] == tenant.users["admin"]
    assert SECRET not in str(row) + tenant.output


@pytest.mark.integration
async def test_invalid_requests(tenant, gateway) -> None:
    results = tenant.call(
        ("PUT", "credentials", "in_app", SMTP, "admin"),
        ("DELETE", "credentials", "in_app", None, "admin"),
        ("PUT", "credentials", "whatsapp", SMTP, "admin"),
        ("PATCH", "channel", "in_app", {"is_enabled": "yes"}, "admin"),
        ("PATCH", "channel", "in_app", {"is_enabled": True, "x": 1}, "admin"),
        ("POST", "test", "email", {}, "admin"),
        ("POST", "test", "email", {"destination": "not-an-email"}, "admin"),
    )
    assert {status for status, _ in results} == {422}
    for _, body in results:
        assert_schema("Error", body)
    assert results[0][1]["code"] == "CREDENTIALS_NOT_SUPPORTED"
    not_configured = tenant.call(("POST", "test", "email", {"destination": "a@example.com"}, "admin"))
    assert not_configured[0][0] == 409
    assert not_configured[0][1]["code"] == "CHANNEL_NOT_CONFIGURED"
    assert gateway.calls == []


@pytest.mark.integration
@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ((422, {"code": "VALIDATION_ERROR"}), (422, "VALIDATION_ERROR")),
        ((409, {"code": "TENANT_SUSPENDED"}), (409, "TENANT_SUSPENDED")),
        ((502, {"code": "PROVIDER_REJECTED"}), (502, "PROVIDER_REJECTED")),
        ((503, {"code": "PROVIDER_UNAVAILABLE"}), (503, "PROVIDER_UNAVAILABLE")),
        ((401, {"code": "UNAUTHORIZED"}), (503, "PROVIDER_UNAVAILABLE")),
    ],
)
async def test_gateway_errors_leave_the_channel_unchanged(tenant, gateway, reply, expected) -> None:
    tenant.call(("PUT", "credentials", "email", SMTP, "admin"))
    before = await tenant.connection.fetch("SELECT * FROM notification_channel")
    gateway.replies = {"PUT credentials": reply, "DELETE credentials": reply}
    results = tenant.call(
        ("PUT", "credentials", "email", SMTP, "admin"),
        ("DELETE", "credentials", "email", None, "admin"),
    )
    assert [(status, body["code"]) for status, body in results] == [expected, expected]
    assert await tenant.connection.fetch("SELECT * FROM notification_channel") == before
    assert SECRET not in tenant.output


@pytest.mark.integration
async def test_tenant_without_gateway(tenant) -> None:
    results = tenant.call(
        ("GET", "list", None, None, "admin"),
        ("PUT", "credentials", "email", SMTP, "admin"),
        ("POST", "test", "in_app", {"destination": "me"}, "admin"),
        enabled=False,
    )
    assert [status for status, _ in results] == [200, 503, 503]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        ({}, ("delivered", None)),
        (
            {"GET deliveries": (200, {"status": "failed_permanent", "reason": "CREDENTIALS_REJECTED"})},
            ("failed", "CREDENTIALS_REJECTED"),
        ),
        (
            {"GET deliveries": (200, {"status": "failed_transient", "reason": "PROVIDER_UNAVAILABLE"})},
            ("failed", "PROVIDER_UNAVAILABLE"),
        ),
        ({"POST deliveries": (503, {})}, ("failed", "PROVIDER_UNAVAILABLE")),
        ({"POST deliveries": (422, {"code": "VALIDATION_ERROR"})}, ("failed", "INVALID_RECIPIENT")),
        ({"POST deliveries": (409, {"code": "TENANT_SUSPENDED"})}, ("suspended", "TENANT_SUSPENDED")),
    ],
)
async def test_channel_test_has_one_attempt(tenant, gateway, replies, expected) -> None:
    gateway.replies = replies
    _, (status, body) = tenant.call(
        ("PUT", "credentials", "email", SMTP, "admin"),
        ("POST", "test", "email", {"destination": " ana@example.com "}, "admin"),
    )
    assert status == 202
    assert (body["status"], body["reason"]) == expected
    sent = [call["body"] for call in gateway.calls if call["method"] == "POST"]
    assert len(sent) == 1
    assert sent[0]["delivery_id"] == body["delivery_id"]
    assert (sent[0]["event_type"], sent[0]["attempt"]) == ("channel.test", 1)
    assert sent[0]["recipient"] == {
        "kind": "merchant", "id": tenant.users["admin"], "email": "ana@example.com",
    }
    row = await tenant.connection.fetchrow(
        """SELECT d.*, e.type, e.processed_at, e.payload FROM notification_delivery d
             JOIN notification_event e ON e.id = d.event_id"""
    )
    assert (row["status"], row["reason"], row["attempts"]) == (*expected, 1)
    assert row["next_attempt_at"] is None and row["processed_at"] is not None
    assert row["destination_masked"] == "a***@example.com"
    assert "ana@" not in str(row) + tenant.output


@pytest.mark.integration
async def test_unknown_result_is_left_for_the_dispatcher(tenant, gateway) -> None:
    gateway.replies = {"GET deliveries": (200, {"status": "pending"})}
    ((_, body),) = tenant.call(("POST", "test", "in_app", {"destination": "me"}, "admin"))
    assert body["status"] == "sent"
    row = await tenant.connection.fetchrow("SELECT * FROM notification_delivery")
    assert row["status"] == "sent" and row["next_attempt_at"] is not None
    assert row["destination_masked"] is None


@pytest.mark.integration
async def test_two_tenants_are_isolated(tenant, gateway, postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        other = await Tenant(connection, url, gateway, "b").add_users()
        tenant.call(("PUT", "credentials", "email", SMTP, "admin"))
        ((status, body),) = other.call(("GET", "list", None, None, "admin"))
        assert status == 200
        assert not next(i for i in body["items"] if i["channel"] == "email")["is_configured"]
        # The admin of one tenant is nobody in the other.
        assert other.call(("GET", "list", None, None, tenant.users["admin"]))[0][0] == 403
        other.call(("PUT", "credentials", "email", SMTP, "admin"))
        assert [call["token"] for call in gateway.calls] == ["token-a", "token-b"]


def test_destinations() -> None:
    module = (MEDUSA / "services" / "notifications" / "recipients.ts").as_uri()
    cases = [
        ["email", "ana@example.com"], ["email", "ana@example"], ["email", "a@b.co,c@d.co"],
        ["sms", "+54 9 11 5555-0000"], ["sms", "1155550000"],
        ["telegram", "-100123"], ["telegram", "abc"],
    ]
    result = run_node_json(
        f"""const m = await import({json.dumps(module)});
console.log(JSON.stringify({json.dumps(cases)}.map(([c, v]) => {{
  const d = m.normalizeDestination(c, v); return d && [d, m.maskDestination(c, d)]; }})));""",
        extra_args=["--experimental-strip-types", "--input-type=module"],
    )
    assert result == [
        ["ana@example.com", "a***@example.com"], None, None, ["+5491155550000", "***00"], None,
        ["-100123", "***23"], None,
    ]


def test_contract_is_valid() -> None:
    from openapi_spec_validator import validate
    from openapi_spec_validator.readers import read_from_filename

    folder = ROOT / "specs" / "004-order-notifications" / "contracts"
    for name in ("medusa-notifications.openapi.yaml", "gateway.openapi.yaml"):
        spec, base_uri = read_from_filename(str(folder / name))
        validate(spec, base_uri=base_uri)
