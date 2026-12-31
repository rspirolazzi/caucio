import type { Pool } from "pg"
import { recordIngestionFailure } from "./events"

const KEEP = "90 days"
/** Small, so that a long backlog never holds many rows at once. */
const BATCH = 1000

/** Delete the closed events of more than 90 days ago. Their deliveries go with them. */
async function deleteOldEvents(pool: Pool): Promise<number> {
  let total = 0
  for (;;) {
    const deleted = await pool.query(
      `DELETE FROM notification_event
        WHERE id IN (
          SELECT event.id FROM notification_event event
           WHERE event.occurred_at < NOW() - interval '${KEEP}'
             AND event.processed_at IS NOT NULL
             AND NOT EXISTS (
               SELECT 1 FROM notification_delivery delivery
                WHERE delivery.event_id = event.id AND delivery.status IN ('pending', 'sent')
             )
           LIMIT ${BATCH}
        )`
    )
    const count = deleted.rowCount ?? 0
    total += count
    if (count < BATCH) return total
  }
}

/**
 * Forget the email and phone of whoever has no open order, no valid link and nothing left
 * to receive. The preferences stay, and a new order brings the contact again.
 */
async function clearContacts(pool: Pool): Promise<number> {
  const cleared = await pool.query(
    `UPDATE notification_consumer consumer
        SET email = NULL, phone = NULL, updated_at = NOW()
      WHERE (consumer.email IS NOT NULL OR consumer.phone IS NOT NULL)
        -- An order that arrives while this runs updates the row, which is then skipped.
        AND consumer.updated_at < NOW() - interval '1 day'
        AND NOT EXISTS (
          SELECT 1 FROM "order" o
            LEFT JOIN order_state_definition state
              ON state.catalog_version = o.state_catalog_version
             AND state.code = o.canonical_status
           WHERE o.notification_consumer_id = consumer.id
             AND state.is_terminal IS NOT TRUE
        )
        AND NOT EXISTS (
          SELECT 1 FROM tracking_link link
           WHERE link.consumer_id = consumer.id
             AND link.revoked_at IS NULL
             AND (link.expires_at IS NULL OR link.expires_at > NOW())
        )
        AND NOT EXISTS (
          SELECT 1 FROM notification_event event
            JOIN "order" o ON o.id = event.order_id
           WHERE o.notification_consumer_id = consumer.id AND event.processed_at IS NULL
        )
        AND NOT EXISTS (
          SELECT 1 FROM notification_delivery delivery
           WHERE delivery.recipient_type = 'consumer'
             AND delivery.recipient_id = consumer.id::text
             AND delivery.status IN ('pending', 'sent')
        )`
  )
  return cleared.rowCount ?? 0
}

/**
 * Forget the events whose order never arrived. The merchant is told, because the channel can have
 * an order that is not here.
 */
async function deleteOrphanEvents(pool: Pool): Promise<number> {
  const deleted = await pool.query<{ channel: string; orders: number }>(
    `WITH deleted AS (
       DELETE FROM channel_early_event
        WHERE received_at < NOW() - interval '7 days'
        RETURNING channel, external_order_id)
     SELECT channel, count(DISTINCT external_order_id)::int AS orders FROM deleted GROUP BY channel`
  )
  let total = 0
  for (const { channel, orders } of deleted.rows) {
    total += orders
    await recordIngestionFailure(pool, {
      channel,
      reason: "ORDER_NOT_RECEIVED",
      count: orders,
      windowStart: new Date(),
    })
  }
  return total
}

export async function applyRetention(
  pool: Pool
): Promise<{ events: number; contacts: number; orphans: number }> {
  return {
    events: await deleteOldEvents(pool),
    contacts: await clearContacts(pool),
    orphans: await deleteOrphanEvents(pool),
  }
}
