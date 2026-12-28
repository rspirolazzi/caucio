import type { Pool, PoolClient } from "pg"
import { wakeDispatcher } from "./notifications/dispatcher"
import { attachConsumer } from "./notifications/recipients"
import { getActiveVersion } from "./order-state-catalog"
import {
  OrderStateTransitionError,
} from "./order-state-types"
import {
  applyTransitionWithClient,
  insertCreationHistory,
  withTransaction,
  type OrderRow,
} from "./order-state-transitions"

export interface IngestedOrderItem {
  external_item_id: string
  sku?: string
  title: string
  quantity: number
  unit_price?: number
  total?: number
  currency?: string
  options?: Record<string, unknown>
}

export interface IngestedCustomer {
  external_id?: string
  name?: string
  email?: string
  phone?: string
  document?: string
  address?: Record<string, unknown>
}

export interface IngestedOrderPayload {
  event_id: string
  channel: string
  external_order_id: string
  status?: string | null
  raw_status: string
  mapping_missing: boolean
  mapping_version?: string | null
  customer?: IngestedCustomer
  items?: IngestedOrderItem[]
  total?: number
  currency?: string
  created_at?: string
  updated_at?: string
}

export interface IngestedOrderResult {
  order_id: string
  created: boolean
  updated: boolean
  status: string | null
  raw_status: string
  mapping_alert_id: string | null
  state_catalog_version: number
  mapping_version: string | null
}

export interface MappingAlert {
  id: string
  order_id: string
  channel: string
  external_order_id: string
  event_id: string
  raw_status: string
  canonical_status: string
  detected_at: string
  resolved_at: string | null
}

interface ExistingOrderRow {
  id: string
  canonical_status: string | null
  state_catalog_version: number
}

function itemRows(payload: IngestedOrderPayload): Array<Record<string, unknown>> {
  return (payload.items ?? []).map((item) => ({
    title: item.title || "Order item",
    quantity: Math.max(1, Number(item.quantity || 1)),
    unit_price: Number(item.unit_price ?? 0),
    metadata: { external_item_id: item.external_item_id, sku: item.sku ?? null },
  }))
}

/**
 * Leave the order with exactly the items of the payload. updateOrders cannot do it:
 * it tries to insert the items again. An item is recognized by its external id.
 */
async function syncItems(
  orderService: any,
  pool: Pool,
  orderId: string,
  items: Array<Record<string, unknown>>
): Promise<void> {
  await withTransaction(pool, async (client) => {
    // Two deliveries of the same event must not add the same item twice.
    await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`order-items:${orderId}`])
    const current = await client.query<{
      id: string
      item_id: string
      external_id: string | null
    }>(
      `SELECT detail.id, detail.item_id, item.metadata->>'external_item_id' AS external_id
         FROM "order" o
         JOIN order_item detail ON detail.order_id = o.id AND detail.version = o.version
         JOIN order_line_item item ON item.id = detail.item_id
        WHERE o.id = $1 AND detail.deleted_at IS NULL AND item.deleted_at IS NULL
        ORDER BY detail.created_at, detail.id`,
      [orderId]
    )
    const remaining = [...current.rows]
    const added: Array<Record<string, unknown>> = []
    for (const item of items) {
      const externalId = (item.metadata as { external_item_id?: unknown }).external_item_id ?? null
      const index = remaining.findIndex((row) => row.external_id === externalId)
      if (index < 0) {
        added.push(item)
        continue
      }
      const [found] = remaining.splice(index, 1)
      await orderService.updateOrderLineItems(found.item_id, item)
    }
    if (remaining.length > 0) {
      await orderService.deleteOrderItems(remaining.map((row) => row.id))
      await orderService.deleteOrderLineItems(remaining.map((row) => row.item_id))
    }
    if (added.length > 0) await orderService.createOrderLineItems(orderId, added)
  })
}

function requestedStatus(payload: IngestedOrderPayload): string | null {
  if (payload.mapping_missing) return null
  return payload.status ?? null
}

async function assertEdge(
  pool: Pool | PoolClient,
  catalogVersion: number,
  fromStatus: string,
  toStatus: string
): Promise<void> {
  const result = await pool.query(
    `SELECT 1 FROM order_state_transition
      WHERE catalog_version = $1 AND from_code = $2 AND to_code = $3
      LIMIT 1`,
    [catalogVersion, fromStatus, toStatus]
  )
  if (!result.rows[0]) {
    throw new OrderStateTransitionError(
      422,
      "INVALID_STATE_TRANSITION",
      `Transition ${fromStatus} -> ${toStatus} is not allowed by the order catalog`
    )
  }
}

async function updateOrderFields(
  client: PoolClient,
  orderId: string,
  payload: IngestedOrderPayload,
  options: {
    created: boolean
    activeVersion: number
    mappingVersion: string | null
  }
): Promise<void> {
  const currency = (payload.currency || "usd").toUpperCase()
  await client.query(
    `UPDATE "order"
        SET channel = $1,
            external_order_id = $2,
            external_total = $3,
            external_currency = $4,
            external_customer = $5::jsonb,
            external_created_at = $6,
            external_updated_at = $7,
            canonical_status = CASE WHEN $8::boolean THEN 'CREATED' ELSE canonical_status END,
            state_catalog_version = CASE WHEN $8::boolean THEN $9 ELSE state_catalog_version END,
            raw_status = $10,
            status_mapping_missing = $11,
            last_event_id = $12,
            mapping_version = $13,
            metadata = COALESCE(metadata, '{}'::jsonb) || $14::jsonb,
            updated_at = NOW()
      WHERE id = $15`,
    [
      payload.channel,
      payload.external_order_id,
      payload.total ?? null,
      currency,
      JSON.stringify(payload.customer ?? null),
      payload.created_at ?? null,
      payload.updated_at ?? null,
      options.created,
      options.activeVersion,
      payload.raw_status,
      payload.mapping_missing,
      payload.event_id,
      options.mappingVersion,
      JSON.stringify({ event_id: payload.event_id }),
      orderId,
    ]
  )
}

/**
 * Create/update the Medusa core order with the Order module and then apply the
 * channel-specific, catalog-versioned state transitions and append-only
 * history. The first event is validated against the active catalog before the
 * core order is created, so an unreachable first status never leaves a partial
 * order behind.
 */
export async function upsertIngestedOrder(
  orderService: any,
  pool: Pool,
  payload: IngestedOrderPayload
): Promise<IngestedOrderResult> {
  const existing = await pool.query(
    `SELECT id, canonical_status, state_catalog_version
       FROM "order"
      WHERE channel = $1 AND external_order_id = $2
      LIMIT 1`,
    [payload.channel, payload.external_order_id]
  )
  const existingRow = existing.rows[0] as ExistingOrderRow | undefined
  const targetStatus = requestedStatus(payload)
  const activeVersion = existingRow
    ? Number(existingRow.state_catalog_version ?? 1)
    : await getActiveVersion(pool)

  if (!existingRow) {
    if (targetStatus && targetStatus !== "CREATED") {
      await assertEdge(pool, activeVersion, "CREATED", targetStatus)
    }
  } else if (
    targetStatus &&
    targetStatus !== (existingRow.canonical_status ?? "CREATED")
  ) {
    await assertEdge(
      pool,
      activeVersion,
      existingRow.canonical_status ?? "CREATED",
      targetStatus
    )
  }

  const currency = (payload.currency || "usd").toUpperCase()
  const medusaCurrency = currency.toLowerCase()
  const customer = payload.customer ?? null
  const items = itemRows(payload)
  let orderId: string
  let created = false

  if (existingRow) {
    orderId = existingRow.id
    const update: Record<string, unknown> = {
      metadata: {
        channel: payload.channel,
        external_order_id: payload.external_order_id,
        event_id: payload.event_id,
      },
    }
    if (payload.customer?.email) update.email = payload.customer.email
    await orderService.updateOrders(orderId, update)
    if (items.length > 0) await syncItems(orderService, pool, orderId, items)
  } else {
    const data: Record<string, unknown> = {
      currency_code: medusaCurrency,
      email: payload.customer?.email ?? null,
      metadata: {
        channel: payload.channel,
        external_order_id: payload.external_order_id,
        event_id: payload.event_id,
      },
      items,
    }
    const createdOrder = await orderService.createOrders(data)
    orderId = createdOrder.id
    created = true
  }

  const mappingVersion = payload.mapping_version ?? null
  try {
    await withTransaction(pool, async (client) => {
      const lockedResult = await client.query(
        `SELECT id, canonical_status, state_catalog_version, channel
           FROM "order"
          WHERE id = $1
          FOR UPDATE`,
        [orderId]
      )
      const locked = lockedResult.rows[0] as OrderRow | undefined
      if (!locked) {
        throw new OrderStateTransitionError(404, "STATE_NOT_FOUND", "Order not found")
      }
      await updateOrderFields(client, orderId, payload, {
        created,
        activeVersion,
        mappingVersion,
      })
      await attachConsumer(client, {
        id: orderId,
        channel: payload.channel,
        customer: payload.customer ?? null,
      })
      if (created) {
        await insertCreationHistory(
          client,
          {
            id: orderId,
            canonical_status: "CREATED",
            state_catalog_version: activeVersion,
            channel: payload.channel,
          },
          { channel: payload.channel, eventId: payload.event_id }
        )
      }
      if (targetStatus) {
        await applyTransitionWithClient(
          client,
          {
            id: orderId,
            canonical_status: created
              ? "CREATED"
              : locked.canonical_status ?? "CREATED",
            state_catalog_version: created
              ? activeVersion
              : locked.state_catalog_version,
            channel: payload.channel,
          },
          targetStatus,
          {
            actor: { type: "system", id: "system" },
            channel: payload.channel,
            eventId: payload.event_id,
          }
        )
      }
    })
  } catch (error) {
    if (created && typeof orderService.deleteOrders === "function") {
      await orderService.deleteOrders(orderId)
    }
    throw error
  }
  // Not awaited: the order never waits for its notifications.
  void wakeDispatcher(pool)

  const refreshed = await pool.query(
    `SELECT canonical_status, state_catalog_version, mapping_version
       FROM "order" WHERE id = $1`,
    [orderId]
  )
  const order = refreshed.rows[0] as
    | {
        canonical_status: string | null
        state_catalog_version: number
        mapping_version: string | null
      }
    | undefined
  const canonicalStatus = order?.canonical_status ?? "CREATED"

  let alertId: string | null = null
  if (payload.mapping_missing) {
    const alert = await pool.query(
      `INSERT INTO order_ingestion_alert
         (order_id, channel, external_order_id, event_id, raw_status, canonical_status)
       VALUES ($1, $2, $3, $4, $5, $6)
       ON CONFLICT (order_id, event_id, raw_status)
       DO UPDATE SET canonical_status = EXCLUDED.canonical_status
       RETURNING id`,
      [
        orderId,
        payload.channel,
        payload.external_order_id,
        payload.event_id,
        payload.raw_status,
        canonicalStatus,
      ]
    )
    alertId = alert.rows[0]?.id ?? null
  }

  return {
    order_id: orderId,
    created,
    updated: !created,
    status: canonicalStatus,
    raw_status: payload.raw_status,
    mapping_alert_id: alertId,
    state_catalog_version: Number(order?.state_catalog_version ?? activeVersion),
    mapping_version: order?.mapping_version ?? mappingVersion,
  }
}

export async function listMappingAlerts(
  pool: Pool,
  options: {
    channel?: string
    resolved?: boolean
    limit?: number
  }
): Promise<MappingAlert[]> {
  const clauses: string[] = []
  const values: unknown[] = []
  if (options.channel) {
    values.push(options.channel)
    clauses.push(`channel = $${values.length}`)
  }
  if (options.resolved === true) {
    clauses.push("resolved_at IS NOT NULL")
  } else if (options.resolved === false) {
    clauses.push("resolved_at IS NULL")
  }
  const limit = Math.max(1, Math.min(1000, Number(options.limit || 50)))
  values.push(limit)
  const where = clauses.length ? `WHERE ${clauses.join(" AND ")}` : ""
  const result = await pool.query(
    `SELECT id, order_id, channel, external_order_id, event_id, raw_status,
            canonical_status, detected_at, resolved_at
       FROM order_ingestion_alert
       ${where}
      ORDER BY detected_at DESC, id
      LIMIT $${values.length}`,
    values
  )
  return result.rows as MappingAlert[]
}
