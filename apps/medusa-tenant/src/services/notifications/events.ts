import type { Pool, PoolClient } from "pg"

/** Events that the dispatcher turns into deliveries. */
export type DispatchedEventType = OrderEventType | "ingestion.failed"

export type OrderEventType = "order.created" | "order.status_changed" | "order.cancelled"

export interface OrderEventInput {
  historyId: string
  orderId: string
  fromStatus: string | null
  toStatus: string
  catalogVersion: number
  /** Sales channel of the order; contact data must never be added here. */
  salesChannel: string | null
  occurredAt: Date | string | null
}

export function orderEventType(fromStatus: string | null, toStatus: string): OrderEventType {
  if (fromStatus === null) return "order.created"
  return toStatus === "CANCELLED" ? "order.cancelled" : "order.status_changed"
}

/**
 * Record the event for one new history row. It must run on the client that owns
 * the transition transaction, so the event and the transition commit together.
 */
export async function insertOrderEvent(client: PoolClient, input: OrderEventInput): Promise<void> {
  await client.query(
    `INSERT INTO notification_event
       (type, dedupe_key, order_id, from_status, to_status, catalog_version, payload, occurred_at)
     VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, COALESCE($8::timestamptz, NOW()))
     ON CONFLICT (dedupe_key) DO NOTHING`,
    [
      orderEventType(input.fromStatus, input.toStatus),
      `history:${input.historyId}`,
      input.orderId,
      input.fromStatus,
      input.toStatus,
      input.catalogVersion,
      JSON.stringify({ sales_channel: input.salesChannel }),
      input.occurredAt,
    ]
  )
}

export interface IngestionFailure {
  channel: string
  /** Code of the cause. It is never the text of the provider. */
  reason: string
  /** Failures seen with the same cause in the window. */
  count: number
  /** Start of the hour in which they failed. */
  windowStart: Date
}

/** One event for each sales channel, reason and hour, however many times it is reported. */
export async function recordIngestionFailure(pool: Pool, failure: IngestionFailure): Promise<void> {
  const hour = `${failure.windowStart.toISOString().slice(0, 13)}Z`
  await pool.query(
    `INSERT INTO notification_event (type, dedupe_key, payload)
     VALUES ('ingestion.failed', $1, $2::jsonb)
     ON CONFLICT (dedupe_key) DO UPDATE SET payload = EXCLUDED.payload
      WHERE (EXCLUDED.payload ->> 'count')::int > (notification_event.payload ->> 'count')::int`,
    [
      `ingestion:${failure.channel}:${failure.reason}:${hour}`,
      JSON.stringify({
        sales_channel: failure.channel,
        reason: failure.reason,
        count: failure.count,
      }),
    ]
  )
}
