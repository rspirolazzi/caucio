import type { Pool } from "pg"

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

function itemRows(payload: IngestedOrderPayload): Array<Record<string, unknown>> {
  return (payload.items ?? []).map((item) => ({
    title: item.title || "Order item",
    quantity: Math.max(1, Number(item.quantity || 1)),
    unit_price: Number(item.unit_price ?? 0),
    metadata: { external_item_id: item.external_item_id, sku: item.sku ?? null },
  }))
}

/**
 * Create/update the Medusa core order with the Order module and then apply the
 * channel-specific columns that are not part of Medusa's Order model. The
 * raw SQL update is guarded by the same channel + external_order_id identity
 * that has the unique index in the database.
 */
export async function upsertIngestedOrder(
  orderService: any,
  pool: Pool,
  payload: IngestedOrderPayload
): Promise<IngestedOrderResult> {
  const existing = await pool.query(
    `SELECT id FROM "order" WHERE channel = $1 AND external_order_id = $2 LIMIT 1`,
    [payload.channel, payload.external_order_id]
  )
  const existingId = existing.rows[0]?.id as string | undefined
  const currency = (payload.currency || "usd").toUpperCase()
  const medusaCurrency = currency.toLowerCase()
  const customer = payload.customer ?? null
  const items = itemRows(payload)
  let orderId: string
  let created = false

  if (existingId) {
    orderId = existingId
    const update: Record<string, unknown> = {
      metadata: {
        channel: payload.channel,
        external_order_id: payload.external_order_id,
        event_id: payload.event_id,
      },
    }
    if (payload.customer?.email) update.email = payload.customer.email
    if (items.length > 0) update.items = items
    await orderService.updateOrders(orderId, update)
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

  const canonicalUpdate = await pool.query(
    `UPDATE "order"
       SET channel = $1,
           external_order_id = $2,
           external_total = $3,
           external_currency = $4,
           external_customer = $5::jsonb,
           external_created_at = $6,
           external_updated_at = $7,
           canonical_status = CASE
             WHEN $8::boolean THEN COALESCE(canonical_status, 'CREATED')
             ELSE COALESCE($9, canonical_status)
           END,
           raw_status = $10,
           status_mapping_missing = $8,
           last_event_id = $11,
           metadata = COALESCE(metadata, '{}'::jsonb) || $12::jsonb,
           updated_at = NOW()
     WHERE id = $13
     RETURNING canonical_status`,
    [
      payload.channel,
      payload.external_order_id,
      payload.total ?? null,
      currency,
      JSON.stringify(customer),
      payload.created_at ?? null,
      payload.updated_at ?? null,
      payload.mapping_missing,
      payload.status ?? null,
      payload.raw_status,
      payload.event_id,
      JSON.stringify({ event_id: payload.event_id }),
      orderId,
    ]
  )
  const canonicalStatus = (canonicalUpdate.rows[0]?.canonical_status as string) ?? "CREATED"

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
  const limit = Math.max(1, Math.min(200, Number(options.limit || 50)))
  values.push(limit)
  const where = clauses.length ? `WHERE ${clauses.join(" AND ")}` : ""
  const result = await pool.query(
    `SELECT id, order_id, channel, external_order_id, event_id, raw_status,
            canonical_status, detected_at, resolved_at
       FROM order_ingestion_alert
       ${where}
      ORDER BY detected_at ASC
      LIMIT $${values.length}`,
    values
  )
  return result.rows as MappingAlert[]
}
