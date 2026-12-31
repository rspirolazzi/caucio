import type { Pool } from "pg"
import type { PanelRole } from "../../lib/panel-actor"
import { type Cursor, cursorTime, PanelError, writeCursor } from "../../lib/panel-routes"
import { CONNECTED, DECIDING } from "../channel-actions/conditions"
import type { ActionKind } from "../channel-actions/rules"
import { loadOptions } from "../channel-actions/store"
import { getActiveVersion, loadStateLabels } from "../order-state-catalog"
import { transitionOrder } from "../order-state-transitions"

export interface StateRef {
  code: string
  label: string
}

/** What somebody decided with the channel, and how it went. */
export interface ChannelAction {
  id: string
  kind: ActionKind
  status: "pending" | "sending" | "confirmed" | "refused" | "failed" | "obsolete"
  /** False if the channel has no such action, or it was not told. */
  notified: boolean
  minutes: number | null
  reason: string | null
  author: string | null
  error_code: string | null
  created_at: string
  finished_at: string | null
}

export interface OrderSummary {
  id: string
  reference: string
  channel: string | null
  status: StateRef
  customer_name: string | null
  total: string | null
  currency: string | null
  created_at: string
  needs_review: boolean
  /** When the channel stops waiting for an answer. Null if it is already answered. */
  respond_by: string | null
  scheduled_for: string | null
  /** Whether this person can accept or reject it now. */
  can_answer: boolean
  channel_action: (ChannelAction & { can_retry: boolean }) | null
}

export interface OrderQuery {
  statuses: string[]
  channels: string[]
  from: string | null
  to: string | null
  search: string | null
  customer?: string
  limit: number
  cursor: Cursor | null
}

interface SummaryRow
  extends Omit<OrderSummary, "status" | "created_at" | "respond_by" | "can_answer" | "channel_action"> {
  respond_by: Date | null
  answerable: boolean
  retryable: boolean
  last_action: ChannelAction | null
  canonical_status: string
  state_catalog_version: number
  created_at: Date
  position: string
}

// Before it has a channel, the order is still being saved.
export const VISIBLE = "o.channel IS NOT NULL"

const iso = (column: string) => `to_char(${column} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')`

const ACTION = `json_build_object(
  'id', a.id, 'kind', a.kind, 'status', a.status, 'notified', a.notified, 'minutes', a.minutes,
  'reason', a.reason, 'error_code', a.error_code, 'created_at', ${iso("a.created_at")},
  'finished_at', ${iso("a.finished_at")},
  'author', COALESCE((SELECT p.email FROM panel_user p WHERE p.id::text = a.requested_by),
                     a.requested_by))`

const IN_TIME = `(o.canonical_status = 'CREATED' AND COALESCE(o.respond_by > now(), true))`

// The last one, also for the list.
const FROM = `"order" o LEFT JOIN LATERAL (
  SELECT a.kind, a.status, ${ACTION} AS action FROM channel_action a
   WHERE a.order_id = o.id ORDER BY a.created_at DESC, a.id DESC LIMIT 1) last ON true`

const SUMMARY = `
  o.id, COALESCE(o.external_order_id, o.id) AS reference, o.channel, o.canonical_status,
  o.state_catalog_version, NULLIF(trim(o.external_customer->>'name'), '') AS customer_name,
  o.external_total::text AS total, o.external_currency AS currency, o.created_at,
  ${cursorTime("o.created_at")} AS position,
  (o.status_mapping_missing OR o.channel_moved_after_close
    OR (o.channel_status IN ('CANCELLED', 'FAILED') AND o.channel_status <> o.canonical_status)
  ) IS TRUE AS needs_review,
  CASE WHEN o.canonical_status = 'CREATED' THEN o.respond_by END AS respond_by,
  o.fulfilment->>'scheduled_for' AS scheduled_for,
  (${IN_TIME} AND ${CONNECTED} AND NOT ${DECIDING}) AS answerable,
  last.action AS last_action,
  (last.status = 'failed' AND CASE WHEN last.kind IN ('accept', 'reject') THEN ${IN_TIME}
    ELSE o.canonical_status NOT IN ('CREATED', 'CANCELLED', 'FAILED', 'DELIVERED') END
  ) IS TRUE AS retryable`

/** Without accents nor capitals. The database does the same with `plainSql`. */
export const plain = (value: string) =>
  value.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
export const plainSql = (...columns: string[]) =>
  `regexp_replace(normalize(lower(concat_ws(' ', ${columns.join(", ")})), NFD),
    '[\\u0300-\\u036f]', '', 'g')`
export const CONTACT = ["name", "email", "phone"].map((field) => `o.external_customer->>'${field}'`)
const PLAIN = plainSql("o.external_order_id", ...CONTACT)

type Labels = Map<number, Map<string, string>>

/** An order keeps the states of its version, so a list can need the labels of several. */
async function loadLabels(pool: Pool, versions: number[]): Promise<Labels> {
  const labels: Labels = new Map()
  for (const version of new Set(versions)) labels.set(version, await loadStateLabels(pool, version))
  return labels
}

const stateOf = (labels: Map<string, string> | undefined, code: string): StateRef => ({
  code,
  label: labels?.get(code) ?? code,
})

function toSummary(row: SummaryRow, labels: Labels, role: PanelRole): OrderSummary {
  return {
    id: row.id,
    reference: row.reference,
    channel: row.channel,
    status: stateOf(labels.get(row.state_catalog_version), row.canonical_status),
    customer_name: row.customer_name,
    total: row.total,
    currency: row.currency,
    created_at: row.created_at.toISOString(),
    needs_review: row.needs_review,
    respond_by: row.respond_by?.toISOString() ?? null,
    scheduled_for: row.scheduled_for,
    can_answer: role !== "read" && row.answerable,
    channel_action: row.last_action && {
      ...row.last_action,
      can_retry: role !== "read" && row.retryable,
    },
  }
}

export async function listOrders(
  pool: Pool,
  query: OrderQuery,
  role: PanelRole
): Promise<{ items: OrderSummary[]; next_cursor: string | null }> {
  const values: unknown[] = []
  const add = (value: unknown) => `$${values.push(value)}`
  const where = [VISIBLE]
  if (query.statuses.length) where.push(`o.canonical_status = ANY (${add(query.statuses)})`)
  if (query.channels.length) where.push(`o.channel = ANY (${add(query.channels)})`)
  if (query.from) where.push(`o.created_at >= ${add(query.from)}::timestamptz`)
  if (query.to) where.push(`o.created_at < ${add(query.to)}::timestamptz`)
  if (query.customer) where.push(`o.notification_consumer_id = ${add(query.customer)}`)
  // Not LIKE, so that % and _ are only text.
  if (query.search) where.push(`strpos(${PLAIN}, ${add(plain(query.search))}) > 0`)
  if (query.cursor) {
    const { at, id } = query.cursor
    where.push(`(o.created_at, o.id) < (${add(at)}::timestamptz, ${add(id)})`)
  }
  const found = await pool.query<SummaryRow>(
    `SELECT ${SUMMARY} FROM ${FROM}
      WHERE ${where.join(" AND ")}
      ORDER BY o.created_at DESC, o.id DESC
      LIMIT ${add(query.limit + 1)}`,
    values
  )
  const rows = found.rows.slice(0, query.limit)
  const last = rows.at(-1)
  const labels = await loadLabels(pool, rows.map((row) => row.state_catalog_version))
  return {
    items: rows.map((row) => toSummary(row, labels, role)),
    next_cursor:
      last && found.rows.length > rows.length ? writeCursor({ at: last.position, id: last.id }) : null,
  }
}

/** The channels with orders, and the states of now followed by the older ones still in use. */
export async function loadFilters(pool: Pool): Promise<{ channels: string[]; states: StateRef[] }> {
  const channels = await pool.query<{ channel: string }>(
    `SELECT DISTINCT o.channel FROM "order" o WHERE ${VISIBLE} ORDER BY 1`
  )
  const states = new Map(await loadStateLabels(pool, await getActiveVersion(pool)))
  const used = await pool.query<{ code: string; version: number }>(
    `SELECT o.canonical_status AS code, max(o.state_catalog_version) AS version
       FROM "order" o WHERE ${VISIBLE} GROUP BY 1 ORDER BY 1`
  )
  const older = used.rows.filter(({ code }) => !states.has(code))
  const labels = await loadLabels(pool, older.map(({ version }) => version))
  for (const { code, version } of older) states.set(code, stateOf(labels.get(version), code).label)
  return {
    channels: channels.rows.map(({ channel }) => channel),
    states: [...states].map(([code, label]) => ({ code, label })),
  }
}

type Data = Record<string, unknown>

const asObject = (value: unknown): Data | null =>
  typeof value === "object" && value !== null && !Array.isArray(value) && Object.keys(value).length
    ? (value as Data)
    : null
const asText = (value: unknown): string | null =>
  (typeof value === "string" && value.trim()) || (typeof value === "number" ? String(value) : null)

/** The identity document stays out: no task needs it. */
function toCustomer(data: Data | null, consumerId: string | null) {
  if (!data) return null
  return {
    // Without these, the consumer only exists for the notifications of this order.
    id: [data.external_id, data.email, data.phone].some(asText) ? consumerId : null,
    name: asText(data.name),
    email: asText(data.email),
    phone: asText(data.phone),
    address: asObject(data.address),
  }
}

async function loadItems(pool: Pool, orderId: string) {
  const found = await pool.query<{
    title: string
    quantity: string
    unit_price: string
    metadata: Data | null
  }>(
    `SELECT item.title, detail.quantity::text, item.unit_price::text, item.metadata
       FROM "order" o
       JOIN order_item detail ON detail.order_id = o.id AND detail.version = o.version
       JOIN order_line_item item ON item.id = detail.item_id
      WHERE o.id = $1 AND detail.deleted_at IS NULL AND item.deleted_at IS NULL
      ORDER BY (item.metadata->>'position')::int NULLS LAST, detail.created_at, detail.id`,
    [orderId]
  )
  return found.rows.map(({ title, quantity, unit_price: price, metadata }) => ({
    id: asText(metadata?.external_item_id),
    title,
    quantity: Number(quantity),
    unit_price: metadata?.price_missing === true ? null : price,
    options: asObject(metadata?.options),
  }))
}

async function loadHistory(pool: Pool, orderId: string, labels: Map<string, string> | undefined) {
  const found = await pool.query<{
    from_status: string | null
    to_status: string
    author: string | null
    channel: string
    occurred_at: Date
  }>(
    // The creation can have the same time as the first change. The actor is an id or an email.
    `SELECT h.from_status, h.to_status, h.channel, h.occurred_at,
            CASE WHEN h.changed_by_type = 'user' THEN COALESCE(
              (SELECT p.email FROM panel_user p
                WHERE p.id::text = h.changed_by OR lower(p.email) = lower(h.changed_by) LIMIT 1),
              h.changed_by) END AS author
       FROM order_status_history h
      WHERE h.order_id = $1
      ORDER BY h.occurred_at, h.from_status IS NOT NULL, h.id`,
    [orderId]
  )
  return found.rows.map((row) => ({
    from: row.from_status === null ? null : stateOf(labels, row.from_status),
    to: stateOf(labels, row.to_status),
    author: row.author,
    source: row.channel,
    occurred_at: row.occurred_at.toISOString(),
  }))
}

/** The actions before the last one, from the newest to the oldest. */
async function loadPreviousActions(pool: Pool, orderId: string): Promise<ChannelAction[]> {
  const found = await pool.query<{ action: ChannelAction }>(
    `SELECT ${ACTION} AS action FROM channel_action a
      WHERE a.order_id = $1 ORDER BY a.created_at DESC, a.id DESC OFFSET 1`,
    [orderId]
  )
  return found.rows.map(({ action }) => action)
}

const orderNotFound = () => new PanelError(404, "ORDER_NOT_FOUND", "The order does not exist")
const isOrderId = (value: string) => /^[\w:.-]{1,255}$/.test(value)

/** For an operation that does not read the order by itself. */
export async function requireOrder(pool: Pool, orderId: string): Promise<void> {
  const visible =
    isOrderId(orderId) &&
    (await pool.query(`SELECT 1 FROM "order" o WHERE o.id = $1 AND ${VISIBLE}`, [orderId])).rowCount
  if (!visible) throw orderNotFound()
}

export async function loadOrder(pool: Pool, orderId: string, role: PanelRole) {
  if (!isOrderId(orderId)) throw orderNotFound()
  const found = await pool.query<
    SummaryRow & {
      external_customer: unknown
      notification_consumer_id: string | null
      raw_status: string | null
      channel_status: string | null
      status_mapping_missing: boolean
      external_created_at: Date | null
      fulfilment: unknown
      connected: boolean
      deciding: boolean
    }
  >(
    `SELECT ${SUMMARY}, o.external_customer, o.notification_consumer_id, o.raw_status,
            o.channel_status, o.status_mapping_missing, o.external_created_at,
            o.fulfilment, ${CONNECTED} AS connected, ${DECIDING} AS deciding
       FROM ${FROM} WHERE o.id = $1 AND ${VISIBLE}`,
    [orderId]
  )
  const row = found.rows[0]
  if (!row) throw orderNotFound()
  const version = row.state_catalog_version
  const labels = await loadLabels(pool, [version])
  const ofVersion = labels.get(version)
  // Until the channel answers, nothing else can change it.
  const next =
    role === "read" || (row.connected && (row.deciding || row.canonical_status === "CREATED"))
      ? []
      : (
          await pool.query<{ code: string }>(
            `SELECT step.to_code AS code
               FROM order_state_transition step
               JOIN order_state_definition state
                 ON state.catalog_version = step.catalog_version AND state.code = step.to_code
              WHERE step.catalog_version = $1 AND step.from_code = $2
              ORDER BY state.sort_order`,
            [version, row.canonical_status]
          )
        ).rows.filter(({ code }) => !row.connected || code !== "CANCELLED")
  const options = row.connected && role !== "read" ? await loadOptions(pool, orderId) : null
  const summary = toSummary(row, labels, role)
  // The order can be further than where the channel admits it.
  if (summary.channel_action?.kind === "cancel" && row.connected && !options?.cancel) {
    summary.channel_action.can_retry = false
  }
  return {
    ...summary,
    items: await loadItems(pool, orderId),
    customer: toCustomer(asObject(row.external_customer), row.notification_consumer_id),
    fulfilment: asObject(row.fulfilment),
    raw_status: row.raw_status,
    // A real channel only stays behind of what was done here, and that is not a difference.
    channel_status:
      row.channel_status && (!row.connected || row.needs_review)
        ? stateOf(ofVersion, row.channel_status)
        : null,
    status_unknown: row.status_mapping_missing,
    channel_created_at: row.external_created_at?.toISOString() ?? null,
    next_states: next.map(({ code }) => stateOf(ofVersion, code)),
    history: await loadHistory(pool, orderId, ofVersion),
    channel_options: options,
    channel_history: await loadPreviousActions(pool, orderId),
  }
}

export interface StatusChange {
  from: string
  to: string
  /** One for each decision of the person. Sending it again changes nothing. */
  key: string
}

export async function changeStatus(
  pool: Pool,
  orderId: string,
  userId: string,
  { from, to, key }: StatusChange
): Promise<void> {
  await requireOrder(pool, orderId)
  await transitionOrder(pool, orderId, to, {
    actor: { type: "user", id: userId },
    channel: "panel",
    idempotencyKey: key,
    expectedStatus: from,
  })
}
