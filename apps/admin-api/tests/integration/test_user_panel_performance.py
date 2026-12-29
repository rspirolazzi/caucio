"""SC-003 and SC-004: with 10,000 orders, everything takes less than 2 seconds in 95 % of the cases."""

from __future__ import annotations

import pytest

from tests.contract.test_user_panel_orders import ITEMS
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

LIMIT_MS = 2000

BODY = """
const { GET: orders } = await load("api/panel/orders/route.ts");
const { GET: filters } = await load("api/panel/orders/filters/route.ts");
const { GET: detail } = await load("api/panel/orders/[order_id]/route.ts");
const { POST: move } = await load("api/panel/orders/[order_id]/transitions/route.ts");
const { GET: customers } = await load("api/panel/customers/route.ts");
const { GET: customer } = await load("api/panel/customers/[customer_id]/route.ts");
await pool.query(`INSERT INTO notification_consumer (identity_key)
  SELECT lpad(n::text, 64, '0') FROM generate_series(0, 3999) n`);
await pool.query(`INSERT INTO "order" (id, external_order_id, channel, canonical_status, created_at, external_customer, notification_consumer_id)
  SELECT 'p' || n, 'R-' || n, CASE n % 3 WHEN 0 THEN 'glovo' ELSE 'rappi' END, CASE n % 4 WHEN 0 THEN 'CREATED' ELSE 'DELIVERED' END,
         now() - n * interval '1 minute',
         jsonb_build_object('external_id', n % 4000, 'name', 'José Pérez ' || n % 4000, 'phone', '+54911' || (10000000 + n % 4000), 'email', 'c' || n % 4000 || '@x.test'), c.id
    FROM generate_series(1, 10000) n JOIN notification_consumer c ON c.identity_key = lpad((n % 4000)::text, 64, '0')`);
await pool.query(`INSERT INTO order_status_history (order_id, to_status, changed_by, changed_by_type, channel, catalog_version)
  SELECT id, 'CREATED', 'system', 'system', channel, 1 FROM "order"`);
await pool.query("ANALYZE");
const token = await login(await person("write"));
const get = (handler, query, params) => call(handler, { ...asking(token, query), params });
const first = (await get(customers)).body.items[0].id;
const work = {
  list: () => get(orders),
  refreshed: () => get(orders, { limit: "200" }),
  filter: () => get(orders, { status: "CREATED", channel: "glovo" }),
  search: () => get(orders, { q: "jose perez 12" }),
  nothing_found: () => get(orders, { q: "zzzz" }),
  filters: () => get(filters),
  detail: () => get(detail, {}, { order_id: "p5" }),
  customers: () => get(customers),
  search_customers: () => get(customers, { q: "11 1000-0123" }),
  customer: () => get(customer, {}, { customer_id: first }),
  change: (i) => call(move, { method: "POST", headers: bearer(token), params: { order_id: `p${(i + 1) * 4}` },
    body: { from_status: "CREATED", to_status: "IN_PREPARATION", idempotency_key: crypto.randomUUID() } }),
};
const times = {}, statuses = new Set();
for (const [name, run] of Object.entries(work)) {
  times[name] = [];
  for (let i = 0; i < 20; i++) {
    const start = performance.now();
    const { status, body } = await run(i);
    // As the server does, writing the answer is part of the time.
    JSON.stringify(body);
    times[name].push(performance.now() - start);
    statuses.add(status);
  }
}
emit({ times, statuses: [...statuses], moved: (await get(orders, { status: "IN_PREPARATION" })).body.items.length });
"""


async def test_ten_thousand_orders(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        out = run_panel(url, BODY)
    assert out["statuses"] == [200] and out["moved"] == 20
    # The 19th of 20 is the percentile 95.
    slowest = {name: round(sorted(times)[18]) for name, times in out["times"].items()}
    print(slowest)
    assert {name: ms for name, ms in slowest.items() if ms >= LIMIT_MS} == {}
