import type { Pool, PoolClient } from "pg"
import { MERCHANT_ROLES } from "./recipients"

/** Events that the dispatcher turns into deliveries. */
export type DispatchedEventType =
  | OrderEventType
  | "ingestion.failed"
  | "channel.action_failed"
  | "channel.credentials_rejected"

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
  /** Id or email of the person who did it, if it was a person. */
  author?: string | null
}

export function orderEventType(fromStatus: string | null, toStatus: string): OrderEventType {
  if (fromStatus === null) return "order.created"
  return toStatus === "CANCELLED" ? "order.cancelled" : "order.status_changed"
}

/**
 * The notices of the merchant application, saved with the event so that no other service can
 * lose them. What a person did is already read for that person. `event` is a previous CTE.
 */
const saveNotices = (roles: string, author: string) => `
  INSERT INTO notification_delivery
    (event_id, recipient_type, recipient_id, channel, status, reason, created_at, expires_at, read_at)
  SELECT event.id, 'merchant', person.id::text, 'in_app',
         CASE WHEN closed.suspended THEN 'suspended' ELSE 'delivered' END,
         CASE WHEN closed.suspended THEN 'TENANT_SUSPENDED' END,
         -- Not the start of the transaction: one that lasted would appear under what was already seen.
         clock_timestamp(), now() + interval '24 hours',
         CASE WHEN lower(${author}::text) IN (person.id::text, lower(person.email)) THEN now() END
    FROM event
    JOIN panel_user person ON person.role = ANY (${roles}::text[]) AND person.revoked_at IS NULL
   CROSS JOIN (SELECT COALESCE(bool_or(suspended), false) AS suspended FROM tenant_access) closed
   WHERE event.type <> 'order.status_changed'
  ON CONFLICT (event_id, recipient_type, recipient_id, channel) DO NOTHING`

/**
 * Record the event for one new history row. It must run on the client that owns
 * the transition transaction, so the event and the transition commit together.
 */
export async function insertOrderEvent(client: PoolClient, input: OrderEventInput): Promise<void> {
  await client.query(
    `WITH event AS (
       INSERT INTO notification_event
         (type, dedupe_key, order_id, from_status, to_status, catalog_version, payload, occurred_at)
       VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, COALESCE($8::timestamptz, NOW()))
       ON CONFLICT (dedupe_key) DO NOTHING
       RETURNING id, type
     ) ${saveNotices("$9", "$10")}`,
    [
      orderEventType(input.fromStatus, input.toStatus),
      `history:${input.historyId}`,
      input.orderId,
      input.fromStatus,
      input.toStatus,
      input.catalogVersion,
      JSON.stringify({ sales_channel: input.salesChannel }),
      input.occurredAt,
      MERCHANT_ROLES,
      input.author ?? null,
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
    `WITH event AS (
       INSERT INTO notification_event (type, dedupe_key, payload)
       VALUES ('ingestion.failed', $1, $2::jsonb)
       ON CONFLICT (dedupe_key) DO UPDATE SET payload = EXCLUDED.payload
        WHERE (EXCLUDED.payload ->> 'count')::int > (notification_event.payload ->> 'count')::int
       RETURNING id, type
     ) ${saveNotices("$3", "NULL")}`,
    [
      `ingestion:${failure.channel}:${failure.reason}:${hour}`,
      JSON.stringify({
        sales_channel: failure.channel,
        reason: failure.reason,
        count: failure.count,
      }),
      MERCHANT_ROLES,
    ]
  )
}

/** Once an hour for each channel, while it goes on. */
export async function recordCredentialsRejected(pool: Pool, channel: string): Promise<void> {
  const hour = `${new Date().toISOString().slice(0, 13)}Z`
  await pool.query(
    `WITH event AS (
       INSERT INTO notification_event (type, dedupe_key, payload)
       VALUES ('channel.credentials_rejected', $1, $2::jsonb)
       ON CONFLICT (dedupe_key) DO NOTHING
       RETURNING id, type
     ) ${saveNotices("$3", "NULL")}`,
    [`credentials:${channel}:${hour}`, JSON.stringify({ sales_channel: channel }), MERCHANT_ROLES]
  )
}

/** Once for each order. It is only useful at once, so it has no email. */
export async function insertExpiring(pool: Pool, orderId: string, channel: string): Promise<void> {
  await pool.query(
    `WITH event AS (
       INSERT INTO notification_event (type, dedupe_key, order_id, payload, processed_at)
       VALUES ('order.expiring', $1, $2, $3::jsonb, now())
       ON CONFLICT (dedupe_key) DO NOTHING
       RETURNING id, type
     ) ${saveNotices("$4", "NULL")}`,
    [`expiring:${orderId}`, orderId, JSON.stringify({ sales_channel: channel }), MERCHANT_ROLES]
  )
}

/** What is being prepared is not what was accepted any more. As the previous one, without email. */
export async function insertModified(
  client: PoolClient,
  change: { orderId: string; eventId: string; salesChannel: string }
): Promise<void> {
  await client.query(
    `WITH event AS (
       INSERT INTO notification_event (type, dedupe_key, order_id, payload, processed_at)
       VALUES ('order.modified', $1, $2, $3::jsonb, now())
       ON CONFLICT (dedupe_key) DO NOTHING
       RETURNING id, type
     ) ${saveNotices("$4", "NULL")}`,
    [
      `modified:${change.orderId}:${change.eventId}`,
      change.orderId,
      JSON.stringify({ sales_channel: change.salesChannel }),
      MERCHANT_ROLES,
    ]
  )
}

/** The channel did not do what a person decided. It is saved with the end of the action. */
export async function insertActionFailed(
  client: PoolClient,
  failure: {
    actionId: string
    /** Trying it again by hand can fail again. */
    attempt: number
    orderId: string
    salesChannel: string
    reason: string
  }
): Promise<void> {
  await client.query(
    `WITH event AS (
       INSERT INTO notification_event (type, dedupe_key, order_id, payload)
       VALUES ('channel.action_failed', $1, $2, $3::jsonb)
       ON CONFLICT (dedupe_key) DO NOTHING
       RETURNING id, type
     ) ${saveNotices("$4", "NULL")}`,
    [
      `action:${failure.actionId}:${failure.attempt}`,
      failure.orderId,
      JSON.stringify({ sales_channel: failure.salesChannel, reason: failure.reason }),
      MERCHANT_ROLES,
    ]
  )
}
