import type { Pool } from "pg"
import { type Cursor, cursorTime, writeCursor } from "../../lib/panel-routes"

export interface Notice {
  id: string
  type:
    | "order.created"
    | "order.cancelled"
    | "order.expiring"
    | "order.modified"
    | "ingestion.failed"
    | "channel.action_failed"
    | "channel.credentials_rejected"
  order_id: string | null
  order_reference: string | null
  channel: string | null
  reason: string | null
  count: number | null
  occurred_at: string
  read: boolean
}

// What happened while the merchant was suspended is not shown.
const OWN = `d.recipient_type = 'merchant' AND d.channel = 'in_app' AND d.status = 'delivered'
  AND d.recipient_id = $1`

export async function countUnread(pool: Pool, userId: string): Promise<number> {
  const found = await pool.query<{ unread: number }>(
    `SELECT count(*)::int AS unread FROM notification_delivery d WHERE ${OWN} AND d.read_at IS NULL`,
    [userId]
  )
  return found.rows[0].unread
}

export async function listNotices(
  pool: Pool,
  userId: string,
  { limit, cursor }: { limit: number; cursor: Cursor | null }
): Promise<{ items: Notice[]; next_cursor: string | null; unread: number }> {
  const values: unknown[] = [userId, limit + 1]
  if (cursor) values.push(cursor.at, cursor.id)
  const found = await pool.query<
    Omit<Notice, "occurred_at"> & { occurred_at: Date; position: string }
  >(
    `SELECT d.id, event.type, event.order_id, COALESCE(o.external_order_id, o.id) AS order_reference,
            event.payload->>'sales_channel' AS channel, event.payload->>'reason' AS reason,
            (event.payload->>'count')::int AS count, event.occurred_at,
            d.read_at IS NOT NULL AS read, ${cursorTime("d.created_at")} AS position
       FROM notification_delivery d
       JOIN notification_event event ON event.id = d.event_id
       LEFT JOIN "order" o ON o.id = event.order_id
      WHERE ${OWN}
        ${cursor ? "AND (d.created_at, d.id) < ($3::timestamptz, $4::uuid)" : ""}
      ORDER BY d.created_at DESC, d.id DESC
      LIMIT $2`,
    values
  )
  const rows = found.rows.slice(0, limit)
  const last = rows.at(-1)
  return {
    items: rows.map(({ position: _position, occurred_at, ...notice }) => ({
      ...notice,
      occurred_at: occurred_at.toISOString(),
    })),
    next_cursor:
      last && found.rows.length > limit ? writeCursor({ at: last.position, id: last.id }) : null,
    unread: await countUnread(pool, userId),
  }
}

/** Some of them, or all up to the last one that the person saw. */
export type ReadNotices = { ids: string[] } | { upTo: string }

export async function markRead(pool: Pool, userId: string, which: ReadNotices): Promise<void> {
  const [condition, value] =
    "ids" in which
      ? ["d.id = ANY ($2::uuid[])", which.ids]
      : [
          `(d.created_at, d.id) <= (SELECT d.created_at, d.id FROM notification_delivery d
                                     WHERE ${OWN} AND d.id = $2::uuid)`,
          which.upTo,
        ]
  await pool.query(
    `UPDATE notification_delivery d SET read_at = now()
      WHERE ${OWN} AND d.read_at IS NULL AND ${condition}`,
    [userId, value]
  )
}
