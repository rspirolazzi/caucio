from __future__ import annotations

import json

from tests.node_helpers import ROOT, run_node_json

CLIENT = ROOT / "apps" / "medusa-tenant" / "src" / "services" / "notifications" / "gateway-client.ts"


def test_gateway_client_requests_and_error_kinds() -> None:
    script = f"""
import http from "node:http";
const {{ NotificationGatewayClient, gatewayClientFromEnv }} = await import({json.dumps(CLIENT.as_uri())});
const seen = [];
let reply = [202, {{ transaction_id: "t" }}];
const server = http.createServer((req, res) => {{
  let body = "";
  req.on("data", (c) => (body += c)).on("end", () => {{
    seen.push([req.method, req.url, req.headers["x-notifications-token"], body && JSON.parse(body).delivery_id]);
    if (reply === "hang") return;
    res.statusCode = reply[0];
    res.end(typeof reply[1] === "string" ? reply[1] : JSON.stringify(reply[1]));
  }});
}});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const baseUrl = `http://127.0.0.1:${{server.address().port}}/internal/notifications/`;
const client = new NotificationGatewayClient({{ baseUrl, token: "tok", timeoutMs: 1500 }});
const kind = async (operation) => {{ try {{ return await operation(); }} catch (e) {{ return [e.kind, e.code]; }} }};
const out = {{ sent: await client.send({{ delivery_id: "d-1" }}) }};
for (const [name, value] of Object.entries({{
  suspended: [409, {{ code: "TENANT_SUSPENDED" }}], invalid: [422, {{ code: "INVALID_RECIPIENT" }}],
  rejected: [502, {{ code: "PROVIDER_REJECTED" }}], token: [401, {{ code: "UNAUTHORIZED" }}],
  limited: [429, {{}}], down: [503, "not json"], garbage: [202, "not json"], hang: "hang",
}})) {{ reply = value; out[name] = await kind(() => client.send({{ delivery_id: "d-1" }})); }}
out.offlineOnTimeout = await client.isOrderOnline("o/1");
reply = [404, {{ code: "NOT_FOUND" }}]; out.missing = await kind(() => client.getResult("d-1", 2));
reply = [200, {{ status: "delivered" }}]; out.result = await client.getResult("d-1", 2);
reply = [200, {{ online: true }}]; out.online = await client.isOrderOnline("o/1");
server.closeAllConnections(); server.close();
out.unreachable = await kind(() => client.send({{ delivery_id: "d-1" }}));
out.unconfigured = gatewayClientFromEnv();
out.first = seen[0]; out.last = seen.at(-1);
console.log(JSON.stringify(out));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types", "--input-type=module"])
    assert result["sent"] == {"transaction_id": "t"}
    assert result["suspended"] == ["suspended", "TENANT_SUSPENDED"]
    assert result["invalid"] == ["permanent", "INVALID_RECIPIENT"]
    assert result["rejected"] == ["transient", "PROVIDER_REJECTED"]
    for name in ("token", "limited", "down", "garbage", "hang", "unreachable"):
        assert result[name][0] == "unavailable", name
    assert result["missing"] is None
    assert result["result"] == {"status": "delivered"}
    assert result["online"] is True
    assert result["offlineOnTimeout"] is False
    assert result["unconfigured"] is None
    assert result["first"] == ["POST", "/internal/notifications/deliveries", "tok", "d-1"]
    assert result["last"][1] == "/internal/notifications/orders/o%2F1/presence"
