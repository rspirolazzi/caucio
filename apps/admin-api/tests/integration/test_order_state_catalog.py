from __future__ import annotations

import time

import pytest

from tests.contract.test_user_panel_orders import ITEMS
from tests.helpers import ADMIN_HEADERS, intake_tenant, run_attempt
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

CHANNELS = [
    "rappi",
    "pedidosya",
    "mercado_libre",
    "glovo",
    "uber_eats",
    "cabify",
]


@pytest.mark.asyncio
async def test_five_tenants_six_channels_catalog_within_five_seconds(
    client, db_session, fake_stack, settings
) -> None:
    fake_stack.state.plans["starter"] = len(CHANNELS)
    for index in range(5):
        result = await intake_tenant(
            db_session,
            stack=fake_stack,
            name=f"Cliente Catálogo {index}",
            channels=CHANNELS,
            order_states=[
                {
                    "code": "PREPARADO",
                    "label": "Preparado",
                    "action": "add",
                    "after": "IN_PREPARATION",
                }
            ],
        )
        await run_attempt(
            db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
        )
        started = time.perf_counter()
        response = await client.get(
            f"/admin/tenants/{result.tenant.id}/order-states",
            headers=ADMIN_HEADERS,
        )
        elapsed = time.perf_counter() - started
        assert response.status_code == 200
        assert response.json()["version"] == 2
        assert elapsed < 5.0


@pytest.mark.asyncio
async def test_catalogs_are_isolated_per_tenant(
    client, db_session, fake_stack, settings
) -> None:
    first = await intake_tenant(
        db_session,
        name="Cliente A Catálogo",
        order_states=[
            {"code": "PREPARADO", "label": "Preparado", "action": "add", "after": "IN_PREPARATION"}
        ],
    )
    second = await intake_tenant(
        db_session,
        name="Cliente B Catálogo",
        order_states=[
            {"code": "LISTO", "label": "Listo", "action": "replace", "replaces_code": "READY"}
        ],
    )
    for result in (first, second):
        await run_attempt(
            db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
        )

    first_catalog = await client.get(
        f"/admin/tenants/{first.tenant.id}/order-states", headers=ADMIN_HEADERS
    )
    second_catalog = await client.get(
        f"/admin/tenants/{second.tenant.id}/order-states", headers=ADMIN_HEADERS
    )
    assert first_catalog.status_code == second_catalog.status_code == 200
    first_codes = {state["code"] for state in first_catalog.json()["states"]}
    second_codes = {state["code"] for state in second_catalog.json()["states"]}
    assert "PREPARADO" in first_codes and "LISTO" not in first_codes
    assert "LISTO" in second_codes and "PREPARADO" not in second_codes


STATES = """
const { randomUUID } = await import("node:crypto");
const { GET, POST } = await load("api/panel/order-states/route.ts");
const { POST: PREVIEW } = await load("api/panel/order-states/preview/route.ts");
const boss = await person("admin"), token = await login(boss);
const send = (handler, method, body) => call(handler, { method, headers: bearer(token), body });
const flow = async () => (await send(GET, "GET")).body;
const save = (base_version, change, request_id = randomUUID()) => send(POST, "POST", { base_version, change, request_id });
const preview = (base_version, change) => send(PREVIEW, "POST", { base_version, change });
const add = (label, after) => ({ action: "add", label, after });
const replace = (label, replaces) => ({ action: "replace", label, replaces });
const remove = (code) => ({ action: "remove", code });
const brief = ({ body }) => body.states.map(({ code, label }) => `${code}=${label}`).slice(0, -2);
const versions = async () => (await pool.query("SELECT version, created_by, created_at, is_active FROM order_state_catalog_version ORDER BY version")).rows;
const activity = async () => (await pool.query("SELECT * FROM panel_activity WHERE action = 'order_states.changed' ORDER BY occurred_at, id")).rows;
"""


@pytest.fixture
async def states(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        yield lambda body: run_panel(url, STATES + body)


async def test_the_flow_changes_one_state_at_a_time(states) -> None:
    out = states("""
const seen = await preview(1, add("  Control   de calidad ", "READY"));
const before = [(await versions()).length, (await flow()).version];
const added = await save(1, add("  Control   de calidad ", "READY"));
const replaced = await save(2, replace("Embalado", "READY"));
const looked = await preview(3, remove("CUSTOM_2"));
const back = await save(3, remove("CUSTOM_2"));
const gone = await save(4, remove("CUSTOM_1"));
const again = await save(5, add("Otro", "CREATED"));
emit({ seen, before, added, replaced: replaced.body, briefs: [added, replaced, back, gone, again].map(brief),
  same: [JSON.stringify(seen.body.states) === JSON.stringify(added.body.states), JSON.stringify(looked.body.states) === JSON.stringify(back.body.states)],
  versions: await versions(), activity: await activity(), boss });""")
    assert (out["seen"]["status"], out["seen"]["body"]["version"]) == (200, 1)
    # Looking at it saves nothing.
    assert out["before"] == [1, 1]
    assert out["same"] == [True, True]
    assert (out["added"]["status"], out["added"]["body"]["version"]) == (201, 2)
    original = [
        "CREATED=Creado", "IN_PREPARATION=En preparación", "READY=Listo / Preparado",
        "IN_TRANSIT=En viaje / Enviado", "DELIVERED=Entregado",
    ]
    quality = "CUSTOM_1=Control de calidad"
    assert out["briefs"] == [
        [*original[:3], quality, *original[3:]],
        [*original[:2], "CUSTOM_2=Embalado", quality, *original[3:]],
        [*original[:3], quality, *original[3:]],
        original,
        # The numbers of the older versions still belong to their orders.
        [original[0], "CUSTOM_3=Otro", *original[1:]],
    ]
    assert out["replaced"]["states"][2] == {
        "code": "CUSTOM_2", "label": "Embalado", "kind": "custom", "is_terminal": False,
        "replaces": "Listo / Preparado",
    }
    assert [row["is_active"] for row in out["versions"]] == [False] * 5 + [True]
    assert {row["created_by"] for row in out["versions"][1:]} == {out["boss"]}
    assert all(row["created_at"] for row in out["versions"])
    assert [(row["target"], row["result"], row["actor_id"]) for row in out["activity"]] == [
        (str(version), "succeeded", out["boss"]) for version in range(2, 7)
    ]


async def test_nobody_overwrites_the_change_of_another_person(states) -> None:
    out = states("""
const both = await Promise.all([save(1, add("Uno", "READY")), save(1, add("Dos", "READY"))]);
const late = [await save(1, add("Tres", "READY")), await preview(1, add("Tres", "READY"))];
const key = randomUUID();
const twice = await Promise.all([save(2, add("Cuatro", "READY"), key), save(2, add("Cuatro", "READY"), key)]);
const later = await save(2, add("Cuatro", "READY"), key);
emit({ both: both.map((one) => one.status).sort(), late: late.map(code),
  twice: [...twice, later].map(({ status, body }) => [status, body.version]), versions: (await versions()).length,
  activity: (await activity()).map((row) => [row.target, row.result, row.error_code]).sort() });""")
    conflict = "STATE_CATALOG_VERSION_CONFLICT"
    assert out["both"] == [201, 409]
    assert out["late"] == [[409, conflict]] * 2
    # A repeated answer is not another change.
    assert out["twice"] == [[201, 3]] * 3
    assert out["versions"] == 3
    assert out["activity"] == [
        ["1", "rejected", conflict], ["1", "rejected", conflict],
        ["2", "succeeded", None], ["3", "succeeded", None],
    ]


async def test_the_orders_keep_the_flow_with_which_they_came(states) -> None:
    out = states("""
const { upsertIngestedOrder } = await load("services/order-ingestion.ts");
const { GET: DETAIL } = await load("api/panel/orders/[order_id]/route.ts");
const { POST: MOVE } = await load("api/panel/orders/[order_id]/transitions/route.ts");
let events = 0;
const orders = { createOrders: async () => {
  const id = randomUUID();
  await pool.query(`INSERT INTO "order" (id) VALUES ($1)`, [id]);
  return { id };
}, updateOrders: async () => {} };
const report = async (external_order_id, status) => (await upsertIngestedOrder(orders, pool, { event_id: `e${++events}`, channel: "rappi",
  external_order_id, status, raw_status: status, mapping_missing: false, items: [] })).order_id;
const see = async (order_id) => { const { body } = await call(DETAIL, { headers: bearer(token), params: { order_id } });
  return [body.status.label, body.next_states.map(({ label }) => label)]; };
const move = (order_id, from_status, to_status) => call(MOVE, { method: "POST", headers: bearer(token), params: { order_id },
  body: { from_status, to_status, idempotency_key: randomUUID() } });
const old = await report("old", "READY");
const before = await see(old);
await save(1, add("Control", "READY"));
await save(2, replace("Embalado", "READY"));
const next = await report("new", "CREATED");
await report("new", "READY");
const packed = await see(next);
const moved = code(await move(next, "CUSTOM_2", "CUSTOM_1"));
const inside = await see(next);
await save(3, remove("CUSTOM_1"));
await save(4, remove("CUSTOM_2"));
const after = [await see(old), await see(next)];
const finished = code(await move(next, "CUSTOM_1", "IN_TRANSIT"));
await report("new", "DELIVERED");
emit({ before, packed, moved, inside, after, finished, end: await see(next), latest: await see(await report("last", "READY")) });""")
    closures = ["Cancelado", "Fallido"]
    plain = ["Listo / Preparado", ["En viaje / Enviado", *closures]]
    assert out["before"] == plain
    # The channel knows nothing about these states, and it still moves the order.
    assert out["packed"] == ["Embalado", ["Control", *closures]]
    assert out["moved"][0] == out["finished"][0] == 200
    assert out["inside"] == ["Control", ["En viaje / Enviado", *closures]]
    assert out["after"] == [plain, out["inside"]]
    assert out["end"] == ["Entregado", []]
    assert out["latest"] == plain


async def test_what_the_flow_does_not_accept(states) -> None:
    out = states("""
const bad = [null, [], "x", {}, { action: "move" }, { action: "toString" }, { action: "add", label: "A" }, { ...add("A", "READY"), code: "MINE" },
  add("  ", "READY"), add("a".repeat(129), "READY"), add("a\\u0000b", "READY"), add(5, "READY"), add("A", "X".repeat(65))];
const invalid = [];
for (const change of bad) invalid.push(code(await save(1, change)), code(await preview(1, change)));
for (const version of ["1", 0, 1.5, 3e9]) invalid.push(code(await save(version, add("A", "READY"))));
invalid.push(code(await save(1, add("A", "READY"), "x")), code(await send(POST, "POST", { base_version: 1, change: add("A", "READY") })));
const rejected = [];
for (const change of [add("A", "DELIVERED"), add("A", "OTHER"), replace("A", "OTHER"), remove("READY"), remove("OTHER"),
  replace("A", "CREATED"), replace("A", "FAILED"), add("entregado", "READY")]) {
  const answers = [code(await save(1, change)), code(await preview(1, change))];
  if (String(answers[0]) !== String(answers[1])) throw new Error("The preview does not say the same");
  rejected.push(answers[0]);
}
// The name of the state that goes away is free.
const reused = await preview(1, replace("listo / preparado", "READY"));
emit({ invalid, rejected, reused: reused.status, versions: (await versions()).length, activity: (await activity()).map((row) => row.result) });""")
    assert {tuple(answer) for answer in out["invalid"]} == {(422, "INVALID_REQUEST")}
    assert out["rejected"] == [
        *[[422, "INVALID_STATE_CATALOG"]] * 5, *[[422, "STATE_REPLACEMENT_NOT_ALLOWED"]] * 2,
        [409, "STATE_KEY_CONFLICT"],
    ]
    assert (out["reused"], out["versions"]) == (200, 1)
    assert out["activity"] == ["rejected"] * 8
