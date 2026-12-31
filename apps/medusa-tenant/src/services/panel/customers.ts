import type { Pool } from "pg"
import { type Cursor, cursorTime, invalidRequest, PanelError, writeCursor } from "../../lib/panel-routes"
import { CONTACT, listOrders, type OrderSummary, plain, plainSql, VISIBLE } from "./orders"

export interface Customer {
  id: string
  name: string | null
  email: string | null
  phone: string | null
  channel: string | null
  order_count: number
  last_order_at: string
}

interface CustomerQuery {
  search: string | null
  limit: number
  cursor: Cursor | null
}

type CustomerRow = Omit<Customer, "last_order_at"> & { last_order_at: Date; position: string }

const ORDERS_SHOWN = 50
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

const field = (name: string) => `NULLIF(trim(o.external_customer->>'${name}'), '')`
/** What the last order that had it says. */
const latest = (name: string) =>
  `(array_agg(${field(name)} ORDER BY o.created_at DESC, o.id DESC)
     FILTER (WHERE ${field(name)} IS NOT NULL))[1] AS ${name}`

const LAST_ORDER = "max(o.created_at)"
const CUSTOMERS = `
  SELECT o.notification_consumer_id AS id, ${["name", "email", "phone"].map(latest).join(", ")},
         max(o.channel) AS channel, count(*)::int AS order_count, ${LAST_ORDER} AS last_order_at,
         ${cursorTime(LAST_ORDER)} AS position
    FROM "order" o
   WHERE ${VISIBLE}`

// The notifications also need a consumer for an order that says nothing about who bought it.
const IDENTIFIED = `bool_or(COALESCE(${["external_id", "email", "phone"].map(field).join(", ")}) IS NOT NULL)`

const toCustomer = ({ position: _, last_order_at, ...row }: CustomerRow): Customer => ({
  ...row,
  last_order_at: last_order_at.toISOString(),
})

/** Each channel writes the phones in its own way, and people read them in another one. */
function phoneDigits(search: string): string | null {
  const digits = search.replace(/\D/g, "")
  return /^[\d\s().+-]+$/.test(search) && digits.length >= 3 ? digits : null
}

/** One for each person and channel: joining two channels could mix different people. */
export async function listCustomers(
  pool: Pool,
  { search, limit, cursor }: CustomerQuery
): Promise<{ items: Customer[]; next_cursor: string | null }> {
  const values: unknown[] = []
  const add = (value: unknown) => `$${values.push(value)}`
  const having = [IDENTIFIED]
  if (search) {
    const matches = [`strpos(${plainSql(...CONTACT)}, ${add(plain(search))}) > 0`]
    const digits = phoneDigits(search)
    if (digits) {
      const phone = `regexp_replace(o.external_customer->>'phone', '\\D', '', 'g')`
      matches.push(`strpos(${phone}, ${add(digits)}) > 0`)
    }
    // Any order: people remember the phone that they had before.
    having.push(`bool_or(${matches.join(" OR ")})`)
  }
  if (cursor) {
    if (!UUID.test(cursor.id)) throw invalidRequest("The cursor is not valid")
    having.push(
      `(${LAST_ORDER}, o.notification_consumer_id) < (${add(cursor.at)}::timestamptz, ${add(cursor.id)}::uuid)`
    )
  }
  const found = await pool.query<CustomerRow>(
    `${CUSTOMERS} AND o.notification_consumer_id IS NOT NULL
      GROUP BY o.notification_consumer_id
     HAVING ${having.join(" AND ")}
      ORDER BY ${LAST_ORDER} DESC, o.notification_consumer_id DESC
      LIMIT ${add(limit + 1)}`,
    values
  )
  const rows = found.rows.slice(0, limit)
  const last = rows.at(-1)
  return {
    items: rows.map(toCustomer),
    next_cursor:
      last && found.rows.length > rows.length ? writeCursor({ at: last.position, id: last.id }) : null,
  }
}

export async function loadCustomer(
  pool: Pool,
  id: string
): Promise<Customer & { orders: OrderSummary[] }> {
  const found = UUID.test(id)
    ? await pool.query<CustomerRow>(
        `${CUSTOMERS} AND o.notification_consumer_id = $1
          GROUP BY o.notification_consumer_id HAVING ${IDENTIFIED}`,
        [id]
      )
    : null
  const row = found?.rows[0]
  if (!row) throw new PanelError(404, "CUSTOMER_NOT_FOUND", "The customer does not exist")
  const orders = await listOrders(pool, {
    statuses: [], channels: [], from: null, to: null, search: null,
    customer: row.id, limit: ORDERS_SHOWN, cursor: null,
    // Its orders are answered from their own screen.
  }, "read")
  return { ...toCustomer(row), orders: orders.items }
}
