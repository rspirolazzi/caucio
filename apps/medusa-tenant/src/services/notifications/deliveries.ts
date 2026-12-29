import type { Pool } from "pg"
import { NotificationChannelError } from "./channels"

export const DELIVERY_STATUSES = new Set([
  "pending",
  "sent",
  "delivered",
  "failed",
  "expired",
  "suspended",
  "disabled",
  "unavailable",
])
const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i
const TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/

export interface DeliveryView {
  id: string
  event_type: string
  order_id: string | null
  recipient_type: "consumer" | "merchant"
  destination_masked: string | null
  channel: string
  status: string
  attempts: number
  reason: string | null
  occurred_at: string
  updated_at: string
}

export interface DeliveryFilters {
  delivery_id?: string
  order_id?: string
  /** Any of these. */
  statuses?: string[]
  recipient_type?: DeliveryView["recipient_type"]
  limit: number
  cursor?: { created_at: string; id: string }
}

function invalid(message: string, code = "VALIDATION_ERROR"): NotificationChannelError {
  return new NotificationChannelError(422, code, message)
}

function parseCursor(value: string): { created_at: string; id: string } {
  try {
    const decoded = JSON.parse(Buffer.from(value, "base64url").toString("utf8")) as {
      created_at?: unknown
      id?: unknown
    }
    const { created_at, id } = decoded
    if (
      typeof created_at === "string" &&
      TIMESTAMP.test(created_at) &&
      !Number.isNaN(Date.parse(created_at)) &&
      typeof id === "string" &&
      UUID.test(id)
    ) {
      return { created_at, id }
    }
  } catch {
    // Reported below, like any other invalid cursor.
  }
  throw invalid("The cursor is not valid", "INVALID_CURSOR")
}

export function parseDeliveryFilters(query: Record<string, unknown>): DeliveryFilters {
  const read = (name: string): string | undefined => {
    const value = query[name]
    if (value === undefined) return undefined
    if (typeof value !== "string" || value === "") throw invalid(`${name} is not valid`)
    return value
  }
  const deliveryId = read("delivery_id")
  if (deliveryId && !UUID.test(deliveryId)) throw invalid("delivery_id must be a UUID")
  const status = read("status")
  if (status && !DELIVERY_STATUSES.has(status)) throw invalid("status is not valid")
  const limit = read("limit") ?? "50"
  if (!/^\d{1,3}$/.test(limit) || Number(limit) < 1 || Number(limit) > 200) {
    throw invalid("limit must be between 1 and 200")
  }
  const cursor = read("cursor")
  return {
    delivery_id: deliveryId,
    order_id: read("order_id"),
    statuses: status ? [status] : undefined,
    limit: Number(limit),
    cursor: cursor ? parseCursor(cursor) : undefined,
  }
}

/** Newest first. The destination is stored masked, so it is safe to return. */
export async function listDeliveries(
  pool: Pool,
  filters: DeliveryFilters
): Promise<{ items: DeliveryView[]; next_cursor: string | null }> {
  const values: unknown[] = []
  const conditions: string[] = []
  const add = (condition: (...placeholders: string[]) => string, ...items: unknown[]) => {
    conditions.push(condition(...items.map((item) => `$${values.push(item)}`)))
  }
  if (filters.delivery_id) add((id) => `d.id = ${id}::uuid`, filters.delivery_id)
  if (filters.order_id) add((id) => `e.order_id = ${id}`, filters.order_id)
  if (filters.statuses?.length) {
    add((statuses) => `d.status = ANY (${statuses}::text[])`, filters.statuses)
  }
  if (filters.recipient_type) add((type) => `d.recipient_type = ${type}`, filters.recipient_type)
  if (filters.cursor) {
    add(
      (at, id) => `(d.created_at, d.id) < (${at}::timestamptz, ${id}::uuid)`,
      filters.cursor.created_at,
      filters.cursor.id
    )
  }
  values.push(filters.limit + 1)
  // position keeps the microseconds, which a JavaScript date would lose.
  const result = await pool.query<
    Omit<DeliveryView, "occurred_at" | "updated_at"> & {
      occurred_at: Date
      updated_at: Date
      position: string
    }
  >(
    `SELECT d.id, e.type AS event_type, e.order_id, d.recipient_type, d.destination_masked,
            d.channel, d.status, d.attempts, d.reason, e.occurred_at, d.updated_at,
            to_char(d.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS position
       FROM notification_delivery d
       JOIN notification_event e ON e.id = d.event_id
      ${conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : ""}
      ORDER BY d.created_at DESC, d.id DESC
      LIMIT $${values.length}`,
    values
  )
  const page = result.rows.slice(0, filters.limit)
  const last = result.rows.length > filters.limit ? page[page.length - 1] : undefined
  return {
    items: page.map(({ position: _position, occurred_at, updated_at, ...row }) => ({
      ...row,
      occurred_at: occurred_at.toISOString(),
      updated_at: updated_at.toISOString(),
    })),
    next_cursor: last
      ? Buffer.from(JSON.stringify({ created_at: last.position, id: last.id })).toString("base64url")
      : null,
  }
}
