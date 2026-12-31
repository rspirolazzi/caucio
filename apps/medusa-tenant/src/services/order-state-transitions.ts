import type { Pool, PoolClient } from "pg"
import { wakeChannelActions } from "./channel-actions/dispatcher"
import { checkChannel, closeOutdated, insertNotices } from "./channel-actions/store"
import { wakeDispatcher } from "./notifications/dispatcher"
import { insertOrderEvent } from "./notifications/events"
import { closeTrackingLink } from "./notifications/tracking-links"
import {
  OrderStateTransitionError,
  type Actor,
  type StateDefinition,
  type StateTransition,
  type StatusHistoryEntry,
  type StatusHistoryList,
  type TransitionResponse,
} from "./order-state-types"

const CLOSURE_STATES = new Set(["CANCELLED", "FAILED"])

export interface OrderRow {
  id: string
  canonical_status: string
  state_catalog_version: number
  channel: string | null
}

interface HistoryRow {
  id: string
  order_id: string
  from_status: string | null
  to_status: string
  changed_by: string
  changed_by_type: "system" | "user"
  channel: string
  event_id: string | null
  idempotency_key: string | null
  catalog_version: number
  reason: string | null
  metadata: Record<string, unknown> | null
  occurred_at: Date | string
}

export interface ApplyTransitionOptions {
  actor: Actor
  channel: string
  eventId?: string | null
  idempotencyKey?: string | null
  reason?: string | null
  metadata?: Record<string, unknown> | null
  /** The caller already decided it with `advances`, so steps can be skipped. */
  skipsSteps?: boolean
  /** What the person was seeing. The change is rejected if the order is no longer there. */
  expectedStatus?: string | null
}

export interface FlowState {
  code: string
  is_terminal: boolean
  sort_order: number
  replaces_code: string | null
}

export async function loadFlow(client: Pool | PoolClient, version: number): Promise<FlowState[]> {
  const result = await client.query<FlowState>(
    `SELECT code, is_terminal, sort_order, replaces_code
       FROM order_state_definition WHERE catalog_version = $1`,
    [version]
  )
  return result.rows
}

/** What a state of the channel is called in this version, where the merchant may have replaced it. */
export function translateStatus(flow: FlowState[], status: string): string {
  const found =
    flow.find((state) => state.replaces_code === status) ??
    flow.find((state) => state.code === status)
  if (found) return found.code
  throw new OrderStateTransitionError(
    422,
    "INVALID_STATE_TRANSITION",
    `The state ${status} does not exist in the catalog version of the order`
  )
}

/**
 * Whether a report of the sales channel moves the order. It can skip steps, because the channel
 * tells what already happened. It never goes back nor reopens an order.
 */
export function advances(flow: FlowState[], from: string, to: string): boolean {
  const current = flow.find((state) => state.code === from)
  const next = flow.find((state) => state.code === to)
  if (!current || !next || current.is_terminal || CLOSURE_STATES.has(from)) return false
  return CLOSURE_STATES.has(to) || next.sort_order > current.sort_order
}

/**
 * Build deterministic edges for a catalog version. The flow is the ordered
 * definitions except the two failure closures. Consecutive flow states are
 * connected and every non-terminal flow state can close to CANCELLED/FAILED.
 */
export function buildEdges(definitions: StateDefinition[]): StateTransition[] {
  const closures = definitions.filter((definition) => CLOSURE_STATES.has(definition.code))
  const flow = definitions
    .filter((definition) => !CLOSURE_STATES.has(definition.code))
    .sort((left, right) => left.position - right.position)
  const keys = new Map<string, StateTransition>()
  for (let index = 0; index < flow.length - 1; index += 1) {
    const from = flow[index]
    const to = flow[index + 1]
    keys.set(`${from.code}->${to.code}`, { from: from.code, to: to.code })
  }
  for (const definition of flow) {
    if (definition.is_terminal) continue
    for (const closure of closures) {
      keys.set(`${definition.code}->${closure.code}`, {
        from: definition.code,
        to: closure.code,
      })
    }
  }
  return [...keys.values()]
}

export async function withTransaction<T>(
  pool: Pool,
  operation: (client: PoolClient) => Promise<T>
): Promise<T> {
  const client = await pool.connect()
  try {
    await client.query("BEGIN")
    const result = await operation(client)
    await client.query("COMMIT")
    return result
  } catch (error) {
    await client.query("ROLLBACK")
    throw error
  } finally {
    client.release()
  }
}

export async function resolveActorRole(
  pool: Pool,
  actor: Actor
): Promise<"admin" | "write" | "system"> {
  if (actor.type === "system") return "system"
  const result = await pool.query(
    `SELECT id, role, must_change_password FROM panel_user
      WHERE (id::text = $1 OR lower(email) = lower($1)) AND revoked_at IS NULL
      LIMIT 1`,
    [actor.id]
  )
  if (result.rows[0]?.must_change_password) {
    throw new OrderStateTransitionError(
      403,
      "PASSWORD_CHANGE_REQUIRED",
      "The temporary password has to be changed first"
    )
  }
  const role = result.rows[0]?.role as string | undefined
  if (!role || (role !== "admin" && role !== "write")) {
    throw new OrderStateTransitionError(
      403,
      "FORBIDDEN",
      "The actor cannot transition order states"
    )
  }
  return role
}

function toIso(value: Date | string): string {
  return value instanceof Date ? value.toISOString() : new Date(value).toISOString()
}

function historyEntry(row: HistoryRow): StatusHistoryEntry {
  return {
    id: row.id,
    order_id: row.order_id,
    from_status: row.from_status,
    to_status: row.to_status,
    changed_by: row.changed_by,
    changed_by_type: row.changed_by_type,
    channel: row.channel,
    event_id: row.event_id,
    idempotency_key: row.idempotency_key,
    catalog_version: row.catalog_version,
    reason: row.reason,
    metadata: row.metadata,
    occurred_at: toIso(row.occurred_at),
  }
}

function responseFromHistory(row: HistoryRow, idempotent: boolean): TransitionResponse {
  return {
    order_id: row.order_id,
    from_status: row.from_status ?? "",
    to_status: row.to_status,
    history_id: row.id,
    catalog_version: row.catalog_version,
    changed_by: row.changed_by,
    changed_by_type: row.changed_by_type,
    occurred_at: toIso(row.occurred_at),
    idempotent,
  }
}

async function findHistory(
  client: PoolClient,
  orderId: string,
  idempotencyKey?: string | null,
  eventId?: string | null,
  toStatus?: string | null
): Promise<HistoryRow | undefined> {
  if (idempotencyKey) {
    const result = await client.query(
      `SELECT * FROM order_status_history
        WHERE order_id = $1 AND idempotency_key = $2
        LIMIT 1`,
      [orderId, idempotencyKey]
    )
    if (result.rows[0]) return result.rows[0] as HistoryRow
  }
  if (eventId && toStatus) {
    const result = await client.query(
      `SELECT * FROM order_status_history
        WHERE order_id = $1 AND event_id = $2 AND to_status = $3
        LIMIT 1`,
      [orderId, eventId, toStatus]
    )
    if (result.rows[0]) return result.rows[0] as HistoryRow
  }
  return undefined
}

async function lastHistory(client: PoolClient, orderId: string): Promise<HistoryRow | undefined> {
  const result = await client.query(
    `SELECT * FROM order_status_history
      WHERE order_id = $1
      ORDER BY occurred_at DESC, id DESC
      LIMIT 1`,
    [orderId]
  )
  return result.rows[0] as HistoryRow | undefined
}

export async function insertCreationHistory(
  client: PoolClient,
  order: OrderRow,
  options: {
    channel: string
    eventId?: string | null
    occurredAt?: string | null
    metadata?: Record<string, unknown> | null
    /** Without a notice of new order. */
    silent?: boolean
  }
): Promise<string> {
  const result = await client.query(
    `INSERT INTO order_status_history
       (order_id, from_status, to_status, changed_by, changed_by_type, channel,
        event_id, catalog_version, reason, metadata, occurred_at)
     VALUES ($1, NULL, 'CREATED', 'system', 'system', $2, $3, $4, 'creation', $5::jsonb,
             COALESCE($6::timestamptz, NOW()))
     ON CONFLICT (order_id, event_id, to_status) WHERE event_id IS NOT NULL
     DO NOTHING
     RETURNING id, occurred_at`,
    [
      order.id,
      options.channel,
      options.eventId ?? null,
      order.state_catalog_version,
      options.metadata ? JSON.stringify(options.metadata) : null,
      options.occurredAt ?? null,
    ]
  )
  if (result.rows[0]?.id) {
    const historyId = result.rows[0].id as string
    if (options.silent) return historyId
    await insertOrderEvent(client, {
      historyId,
      orderId: order.id,
      fromStatus: null,
      toStatus: "CREATED",
      catalogVersion: order.state_catalog_version,
      salesChannel: order.channel,
      occurredAt: result.rows[0].occurred_at ?? null,
    })
    return historyId
  }
  const existing = await client.query(
    `SELECT id FROM order_status_history
      WHERE order_id = $1 AND event_id = $2 AND to_status = 'CREATED'
      LIMIT 1`,
    [order.id, options.eventId ?? null]
  )
  return (existing.rows[0]?.id as string) ?? ""
}

/**
 * Apply one transition using the order's pinned catalog version. The caller
 * owns the transaction and must have locked the order row.
 */
export async function applyTransitionWithClient(
  client: PoolClient,
  order: OrderRow,
  toStatus: string,
  options: ApplyTransitionOptions
): Promise<TransitionResponse> {
  const fromStatus = order.canonical_status
  const existing = await findHistory(
    client,
    order.id,
    options.idempotencyKey,
    options.eventId,
    toStatus
  )
  if (existing) return responseFromHistory(existing, true)

  // After the key: a repeated request finds the order already moved, and that is not a conflict.
  if (options.expectedStatus && options.expectedStatus !== fromStatus) {
    throw new OrderStateTransitionError(
      409,
      "ORDER_CHANGED",
      `The order is no longer in ${options.expectedStatus}`
    )
  }

  if (toStatus === fromStatus) {
    const last = await lastHistory(client, order.id)
    if (!last) {
      throw new OrderStateTransitionError(
        409,
        "ORDER_STATE_HISTORY_MISSING",
        "The order has no status history to confirm an idempotent transition"
      )
    }
    return {
      ...responseFromHistory(last, true),
      from_status: fromStatus,
      to_status: toStatus,
    }
  }

  if (!options.skipsSteps) {
    const edge = await client.query(
      `SELECT 1 FROM order_state_transition
        WHERE catalog_version = $1 AND from_code = $2 AND to_code = $3
        LIMIT 1`,
      [order.state_catalog_version, fromStatus, toStatus]
    )
    if (!edge.rows[0]) {
      throw new OrderStateTransitionError(
        422,
        "INVALID_STATE_TRANSITION",
        `Transition ${fromStatus} -> ${toStatus} is not allowed by catalog version ${order.state_catalog_version}`
      )
    }
  }

  const inserted = await client.query(
    `INSERT INTO order_status_history
       (order_id, from_status, to_status, changed_by, changed_by_type, channel,
        event_id, idempotency_key, catalog_version, reason, metadata)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb)
     RETURNING *`,
    [
      order.id,
      fromStatus,
      toStatus,
      options.actor.id,
      options.actor.type,
      options.channel,
      options.eventId ?? null,
      options.idempotencyKey ?? null,
      order.state_catalog_version,
      options.reason ?? null,
      options.metadata ? JSON.stringify(options.metadata) : null,
    ]
  )
  await client.query(
    `UPDATE "order" SET canonical_status = $1, updated_at = NOW() WHERE id = $2`,
    [toStatus, order.id]
  )
  await closeTrackingLink(client, order.id)
  const history = inserted.rows[0] as HistoryRow
  await insertOrderEvent(client, {
    historyId: history.id,
    orderId: order.id,
    fromStatus,
    toStatus,
    catalogVersion: order.state_catalog_version,
    salesChannel: order.channel,
    occurredAt: history.occurred_at,
    author: options.actor.type === "user" ? options.actor.id : null,
  })
  return responseFromHistory(history, false)
}

export async function transitionOrder(
  pool: Pool,
  orderId: string,
  toStatus: string,
  request: {
    actor: Actor
    channel?: string
    idempotencyKey?: string | null
    reason?: string | null
    expectedStatus?: string | null
  }
): Promise<TransitionResponse> {
  if (request.actor.type === "user") {
    await resolveActorRole(pool, request.actor)
  }
  const client = await pool.connect()
  try {
    await client.query("BEGIN")
    const orderResult = await client.query(
      `SELECT id, canonical_status, state_catalog_version, channel
         FROM "order"
        WHERE id = $1
        FOR UPDATE`,
      [orderId]
    )
    const order = orderResult.rows[0] as OrderRow | undefined
    if (!order) {
      throw new OrderStateTransitionError(404, "STATE_NOT_FOUND", "Order not found")
    }
    if (order.channel) await checkChannel(client, orderId, toStatus)
    const response = await applyTransitionWithClient(client, order, toStatus, {
      actor: request.actor,
      channel: request.channel ?? "panel",
      idempotencyKey: request.idempotencyKey ?? null,
      reason: request.reason ?? null,
      expectedStatus: request.expectedStatus ?? null,
    })
    if (order.channel && !response.idempotent) {
      if (request.actor.type === "user") {
        await insertNotices(client, order, toStatus, request.actor.id)
      }
      await closeOutdated(client, orderId, toStatus)
    }
    await client.query("COMMIT")
    // Not awaited: the transition never waits for its notifications, nor for the channel.
    if (!response.idempotent) {
      void wakeDispatcher(pool)
      if (order.channel) wakeChannelActions(pool)
    }
    console.log(
      JSON.stringify({
        event: "order_state_transition",
        order_id: response.order_id,
        from_status: response.from_status,
        to_status: response.to_status,
        changed_by_type: response.changed_by_type,
        channel: request.channel ?? "panel",
        catalog_version: response.catalog_version,
        idempotent: response.idempotent === true,
      })
    )
    return response
  } catch (error) {
    await client.query("ROLLBACK")
    throw error
  } finally {
    client.release()
  }
}

export async function listStatusHistory(
  pool: Pool,
  orderId: string,
  options: { limit?: number; cursor?: string | null } = {}
): Promise<StatusHistoryList> {
  const order = await pool.query(`SELECT 1 FROM "order" WHERE id = $1 LIMIT 1`, [orderId])
  if (!order.rows[0]) {
    throw new OrderStateTransitionError(404, "STATE_NOT_FOUND", "Order not found")
  }
  const limit = Math.max(1, Math.min(200, Number(options.limit ?? 50)))
  const values: unknown[] = [orderId]
  let cursorClause = ""
  if (options.cursor) {
    let decoded: { occurred_at: string; id: string }
    try {
      decoded = JSON.parse(Buffer.from(options.cursor, "base64url").toString("utf8"))
    } catch {
      throw new OrderStateTransitionError(422, "INVALID_CURSOR", "The history cursor is invalid")
    }
    values.push(decoded.occurred_at, decoded.id)
    cursorClause = "AND (occurred_at, id) > ($2::timestamptz, $3::uuid)"
  }
  values.push(limit + 1)
  const result = await pool.query(
    `SELECT * FROM order_status_history
      WHERE order_id = $1 ${cursorClause}
      ORDER BY occurred_at ASC, id ASC
      LIMIT $${values.length}`,
    values
  )
  const rows = result.rows as HistoryRow[]
  const hasMore = rows.length > limit
  const page = hasMore ? rows.slice(0, limit) : rows
  const nextCursor = hasMore
    ? Buffer.from(
        JSON.stringify({ occurred_at: page[page.length - 1].occurred_at, id: page[page.length - 1].id }),
        "utf8"
      ).toString("base64url")
    : null
  return { items: page.map(historyEntry), next_cursor: nextCursor }
}
