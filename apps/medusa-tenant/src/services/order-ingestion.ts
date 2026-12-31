import { isDeepStrictEqual } from "node:util"
import type { Pool, PoolClient } from "pg"
import { wakeDispatcher } from "./notifications/dispatcher"
import { wakeChannelActions } from "./channel-actions/dispatcher"
import { closeOutdated } from "./channel-actions/store"
import { insertModified } from "./notifications/events"
import { attachConsumer } from "./notifications/recipients"
import { getActiveVersion } from "./order-state-catalog"
import {
  OrderStateTransitionError,
} from "./order-state-types"
import {
  advances,
  applyTransitionWithClient,
  insertCreationHistory,
  type FlowState,
  loadFlow,
  translateStatus,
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
  /** What the channel asks back when the merchant answers. */
  channel_item?: Record<string, unknown>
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
  /** Format of a real channel. Without it, the order is of the test format. */
  channel_contract?: string | null
  respond_by?: string | null
  /** Pickup code, who delivers, amount to collect... Only what the channel told. */
  fulfilment?: Record<string, unknown> | null
  /** An event that does not have the order. It can arrive before it. */
  partial?: boolean
}

export interface IngestedOrderResult {
  /** Null if it is an event that is waiting for its order. */
  order_id: string | null
  created: boolean
  updated: boolean
  status: string | null
  /** Whether the order is in the state that the channel reported. */
  status_applied: boolean
  raw_status: string
  mapping_alert_id: string | null
  /** Null while there is no order. */
  state_catalog_version: number | null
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
  channel_contract: string | null
  external_updated_at: Date | null
}

function itemRows(payload: IngestedOrderPayload): Array<Record<string, unknown>> {
  return (payload.items ?? []).map((item, position) => ({
    title: item.title || "Order item",
    quantity: Math.max(1, Number(item.quantity || 1)),
    unit_price: Number(item.unit_price ?? 0),
    metadata: {
      external_item_id: item.external_item_id,
      sku: item.sku ?? null,
      // Saved together, they have the same time and ids without order.
      position,
      options: item.options ?? null,
      // The Order module does not accept an item without a price.
      price_missing: item.unit_price === undefined || item.unit_price === null,
      ...(item.channel_item && { channel_item: item.channel_item }),
    },
  }))
}

/**
 * Leave the order with exactly the items of the payload. updateOrders cannot do it:
 * it tries to insert the items again. An item is recognized by its external id.
 * Returns whether something of what has to be prepared or charged changed.
 */
async function syncItems(
  orderService: any,
  pool: Pool,
  orderId: string,
  items: Array<Record<string, unknown>>
): Promise<boolean> {
  return withTransaction(pool, async (client) => {
    // Two deliveries of the same event must not add the same item twice.
    await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`order-items:${orderId}`])
    const current = await client.query<{
      id: string
      item_id: string
      external_id: string | null
      title: string
      quantity: string
      unit_price: string
      options: unknown
    }>(
      `SELECT detail.id, detail.item_id, item.metadata->>'external_item_id' AS external_id,
              item.title, detail.quantity, item.unit_price, item.metadata->'options' AS options
         FROM "order" o
         JOIN order_item detail ON detail.order_id = o.id AND detail.version = o.version
         JOIN order_line_item item ON item.id = detail.item_id
        WHERE o.id = $1 AND detail.deleted_at IS NULL AND item.deleted_at IS NULL
        ORDER BY detail.created_at, detail.id`,
      [orderId]
    )
    const remaining = [...current.rows]
    const added: Array<Record<string, unknown>> = []
    let changed = false
    for (const item of items) {
      const { external_item_id: externalId = null, options } = item.metadata as {
        external_item_id?: unknown
        options: unknown
      }
      const index = remaining.findIndex((row) => row.external_id === externalId)
      if (index < 0) {
        added.push(item)
        continue
      }
      const [found] = remaining.splice(index, 1)
      changed ||=
        found.title !== item.title ||
        Number(found.quantity) !== item.quantity ||
        Number(found.unit_price) !== item.unit_price ||
        !isDeepStrictEqual(found.options ?? null, options)
      await orderService.updateOrderLineItems(found.item_id, item)
    }
    if (remaining.length > 0) {
      await orderService.deleteOrderItems(remaining.map((row) => row.id))
      await orderService.deleteOrderLineItems(remaining.map((row) => row.item_id))
    }
    if (added.length > 0) await orderService.createOrderLineItems(orderId, added)
    return changed || remaining.length > 0 || added.length > 0
  })
}

/** Closed, or expired before anybody accepted it: there is nothing to prepare. */
function arrivedTooLate(told: IngestedOrderPayload[]): boolean {
  const states = told.map(({ status }) => status ?? "CREATED")
  if (states.some((status) => ["DELIVERED", "CANCELLED", "FAILED"].includes(status))) return true
  const limit = told[0].respond_by
  return (
    Boolean(limit && Date.parse(limit) <= Date.now()) &&
    states.every((status) => status === "CREATED")
  )
}

function requestedStatus(payload: IngestedOrderPayload): string | null {
  if (payload.mapping_missing) return null
  return payload.status ?? null
}

async function updateOrderFields(
  client: PoolClient,
  orderId: string,
  payload: IngestedOrderPayload,
  options: {
    created: boolean
    activeVersion: number
    mappingVersion: string | null
    channelStatus: string | null
  }
): Promise<void> {
  // An event that is known and says nothing about the state.
  const withoutEffect = !payload.mapping_missing && !payload.status
  // Some events only tell the status: what they do not have keeps its value.
  await client.query(
    `UPDATE "order"
        SET channel = $1,
            external_order_id = $2,
            external_total = COALESCE($3, external_total),
            external_currency = COALESCE($4, external_currency),
            external_customer = COALESCE($5::jsonb, external_customer),
            external_created_at = COALESCE($6, external_created_at),
            external_updated_at = COALESCE($7, external_updated_at),
            canonical_status = CASE WHEN $8::boolean THEN 'CREATED' ELSE canonical_status END,
            state_catalog_version = CASE WHEN $8::boolean THEN $9 ELSE state_catalog_version END,
            raw_status = $10,
            status_mapping_missing = $11,
            last_event_id = $12,
            mapping_version = $13,
            metadata = COALESCE(metadata, '{}'::jsonb) || $14::jsonb,
            channel_status = CASE WHEN $17::boolean THEN channel_status ELSE $16::varchar END,
            channel_contract = CASE WHEN $8::boolean THEN $18 ELSE channel_contract END,
            respond_by = CASE WHEN $8::boolean THEN $19::timestamptz ELSE respond_by END,
            -- A whole order replaces it, so that an amount already paid is not collected.
            fulfilment = CASE
              WHEN $20::jsonb IS NULL THEN fulfilment
              WHEN $21::boolean THEN COALESCE(fulfilment, '{}'::jsonb) || $20::jsonb
              ELSE jsonb_strip_nulls(jsonb_build_object(
                'cancelled_by', fulfilment->'cancelled_by',
                'cancel_reason', fulfilment->'cancel_reason')) || $20::jsonb END,
            channel_moved_after_close = CASE
              WHEN $16::varchar = canonical_status THEN false
              WHEN canonical_status IN ('CANCELLED', 'FAILED')
                AND $16::varchar IS DISTINCT FROM channel_status AND $16::varchar IS NOT NULL THEN true
              ELSE channel_moved_after_close END,
            updated_at = NOW()
      WHERE id = $15`,
    [
      payload.channel,
      payload.external_order_id,
      payload.total ?? null,
      payload.currency?.toUpperCase() || null,
      payload.customer ? JSON.stringify(payload.customer) : null,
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
      options.channelStatus,
      withoutEffect,
      payload.channel_contract ?? null,
      payload.respond_by ?? null,
      payload.fulfilment ? JSON.stringify(payload.fulfilment) : null,
      payload.partial === true,
    ]
  )
}

const FIND_ORDER = `
  SELECT id, canonical_status, state_catalog_version, channel_contract, external_updated_at
    FROM "order"
   WHERE channel = $1 AND external_order_id = $2
   LIMIT 1`

/** Held until the end of the transaction: an event must not miss an order that is being created. */
async function lockExternalOrder(client: PoolClient, payload: IngestedOrderPayload) {
  await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [
    `external-order:${payload.channel}:${payload.external_order_id}`,
  ])
}

/** Keep an event until its order arrives. False if the order is already here. */
async function keepEarlyEvent(pool: Pool, payload: IngestedOrderPayload): Promise<boolean> {
  return withTransaction(pool, async (client) => {
    await lockExternalOrder(client, payload)
    const found = await client.query(FIND_ORDER, [payload.channel, payload.external_order_id])
    if (found.rows[0]) return false
    // Only what an event has: never data of a buyer.
    const {
      event_id, channel, external_order_id, status, raw_status, mapping_missing, mapping_version,
      updated_at, fulfilment,
    } = payload
    await client.query(
      `INSERT INTO channel_early_event (channel, external_order_id, event_id, payload)
       VALUES ($1, $2, $3, $4::jsonb)
       ON CONFLICT DO NOTHING`,
      [
        channel,
        external_order_id,
        event_id,
        JSON.stringify({
          event_id, channel, external_order_id, status, raw_status, mapping_missing,
          mapping_version, updated_at, fulfilment, partial: true,
        }),
      ]
    )
    return true
  })
}

/** The events that arrived before their order, as they happened. They are not needed any more. */
async function takeEarlyEvents(
  client: PoolClient,
  payload: IngestedOrderPayload
): Promise<IngestedOrderPayload[]> {
  const taken = await client.query<{ payload: IngestedOrderPayload }>(
    `WITH taken AS (
       DELETE FROM channel_early_event
        WHERE channel = $1 AND external_order_id = $2
        RETURNING payload, received_at)
     SELECT payload FROM taken
      ORDER BY COALESCE((payload->>'updated_at')::timestamptz, received_at), received_at`,
    [payload.channel, payload.external_order_id]
  )
  return taken.rows.map((row) => row.payload)
}

/** The transition that the channel reports, if it moves the order forward. */
async function follow(
  client: PoolClient,
  order: OrderRow,
  flow: FlowState[],
  payload: IngestedOrderPayload,
  status: string | null
): Promise<string> {
  if (!status || !advances(flow, order.canonical_status, status)) return order.canonical_status
  await applyTransitionWithClient(client, order, status, {
    actor: { type: "system", id: "system" },
    channel: payload.channel,
    eventId: payload.event_id,
    skipsSteps: true,
  })
  return status
}

async function saveMappingAlert(
  database: Pool | PoolClient,
  orderId: string,
  payload: IngestedOrderPayload,
  canonicalStatus: string
): Promise<string | null> {
  const alert = await database.query(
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
  return alert.rows[0]?.id ?? null
}

/**
 * Create/update the Medusa core order with the Order module and then apply the
 * channel-specific, catalog-versioned state transitions and append-only
 * history. A status that the catalog does not have is rejected before anything
 * is written, so it never leaves a partial order behind.
 */
export async function upsertIngestedOrder(
  orderService: any,
  pool: Pool,
  payload: IngestedOrderPayload
): Promise<IngestedOrderResult> {
  try {
    return await upsertOnce(orderService, pool, payload)
  } catch (error) {
    // Another notice created it at the same time. Convoy would wait half a minute to try again.
    const { code, constraint } = (error ?? {}) as { code?: string; constraint?: string }
    if (code !== "23505" || constraint !== "uq_order_channel_external_order_id") throw error
    return upsertOnce(orderService, pool, payload)
  }
}

async function upsertOnce(
  orderService: any,
  pool: Pool,
  payload: IngestedOrderPayload
): Promise<IngestedOrderResult> {
  const find = async () =>
    (await pool.query(FIND_ORDER, [payload.channel, payload.external_order_id]))
      .rows[0] as ExistingOrderRow | undefined
  let existingRow = await find()
  if (!existingRow && payload.partial) {
    if (await keepEarlyEvent(pool, payload)) {
      return {
        order_id: null,
        created: false,
        updated: false,
        status: null,
        status_applied: false,
        raw_status: payload.raw_status,
        mapping_alert_id: null,
        state_catalog_version: null,
        mapping_version: payload.mapping_version ?? null,
      }
    }
    existingRow = await find()
  }
  const activeVersion = existingRow
    ? Number(existingRow.state_catalog_version ?? 1)
    : await getActiveVersion(pool)
  const reported = requestedStatus(payload)
  // The version of an order never changes, so this can be read without locking it.
  // Those that waited for a new order are not known yet.
  const flow =
    reported || (!existingRow && payload.channel_contract) ? await loadFlow(pool, activeVersion) : []
  const targetStatus = reported ? translateStatus(flow, reported) : null

  // The Order module requires one. `external_currency` stays empty if nobody informed it.
  const medusaCurrency = (payload.currency || "usd").toLowerCase()
  const items = itemRows(payload)
  // Real channels repeat and disorder their notices. What an older one tells is already old.
  const outdated = Boolean(
    existingRow?.channel_contract &&
      existingRow.external_updated_at &&
      payload.updated_at &&
      Date.parse(payload.updated_at) < existingRow.external_updated_at.getTime()
  )
  let orderId: string
  let created = false
  let itemsChanged = false

  if (existingRow && outdated) {
    orderId = existingRow.id
  } else if (existingRow) {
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
    if (items.length > 0) itemsChanged = await syncItems(orderService, pool, orderId, items)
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
      if (created && payload.channel_contract) await lockExternalOrder(client, payload)
      const lockedResult = await client.query(
        `SELECT id, canonical_status, state_catalog_version, channel, external_total
           FROM "order"
          WHERE id = $1
          FOR UPDATE`,
        [orderId]
      )
      const locked = lockedResult.rows[0] as
        | (OrderRow & { external_total: string | null })
        | undefined
      if (!locked) {
        throw new OrderStateTransitionError(404, "STATE_NOT_FOUND", "Order not found")
      }
      if (!outdated) {
        await updateOrderFields(client, orderId, payload, {
          created,
          activeVersion,
          mappingVersion,
          channelStatus: targetStatus,
        })
        await attachConsumer(
          client,
          { id: orderId, channel: payload.channel, customer: payload.customer ?? null },
          { onlyIdentified: true }
        )
      }
      const early = created && payload.channel_contract ? await takeEarlyEvents(client, payload) : []
      if (created) {
        await insertCreationHistory(
          client,
          {
            id: orderId,
            canonical_status: "CREATED",
            state_catalog_version: activeVersion,
            channel: payload.channel,
          },
          {
            channel: payload.channel,
            eventId: payload.event_id,
            // Nobody has to run to prepare it.
            silent: payload.channel_contract
              ? arrivedTooLate([payload, ...early])
              : false,
          }
        )
      }
      // Decided with the order locked: a person could have changed it meanwhile.
      const order: OrderRow = {
        id: orderId,
        canonical_status: created ? "CREATED" : locked.canonical_status ?? "CREATED",
        state_catalog_version: created ? activeVersion : locked.state_catalog_version,
        channel: payload.channel,
      }
      order.canonical_status = await follow(client, order, flow, payload, targetStatus)
      for (const event of early) {
        const status = requestedStatus(event)
        const target = status ? translateStatus(flow, status) : null
        await updateOrderFields(client, orderId, event, {
          created: false,
          activeVersion,
          mappingVersion: event.mapping_version ?? mappingVersion,
          channelStatus: target,
        })
        order.canonical_status = await follow(client, order, flow, event, target)
        if (event.mapping_missing) {
          await saveMappingAlert(client, orderId, event, order.canonical_status)
        }
      }
      if (!created) await closeOutdated(client, orderId, order.canonical_status)
      const totalChanged =
        typeof payload.total === "number" &&
        locked.external_total !== null &&
        Number(locked.external_total) !== payload.total
      // Before accepting it, whoever answers already sees it as it is now.
      if (
        payload.channel_contract && !created && !outdated && (itemsChanged || totalChanged) &&
        locked.canonical_status !== "CREATED" &&
        !["CANCELLED", "FAILED"].includes(order.canonical_status)
      ) {
        await insertModified(client, {
          orderId,
          eventId: payload.event_id,
          salesChannel: payload.channel,
        })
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
  // It has a time to answer, or a decision that this notice closed.
  if (payload.channel_contract) wakeChannelActions(pool)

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

  const alertId = payload.mapping_missing
    ? await saveMappingAlert(pool, orderId, payload, canonicalStatus)
    : null

  return {
    order_id: orderId,
    created,
    updated: !created,
    status: canonicalStatus,
    status_applied: targetStatus !== null && canonicalStatus === targetStatus,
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
