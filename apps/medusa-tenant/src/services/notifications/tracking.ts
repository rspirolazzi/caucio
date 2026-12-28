import type { Pool } from "pg"
import { loadMerchantName } from "../../lib/merchant-profile"
import { loadStateLabels } from "../order-state-catalog"
import type { NotificationGatewayClient } from "./gateway-client"
import {
  type OfferedChannel,
  type Preferences,
  loadOfferedChannels,
  loadPreferences,
} from "./preferences"
import { refreshTelegramLink } from "./telegram"

export interface StatusEntry {
  label: string
  occurred_at: string
}

export interface TrackingView {
  merchant_name: string
  order_reference: string
  status: StatusEntry
  history: StatusEntry[]
  channels: OfferedChannel[]
  preferences: Preferences
}

/** What the holder of a valid link can see. It never includes contact data or amounts. */
export async function getTracking(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  link: { orderId: string; consumerId: string }
): Promise<TrackingView | null> {
  const orders = await pool.query<{ external_order_id: string | null; state_catalog_version: number }>(
    `SELECT external_order_id, state_catalog_version FROM "order" WHERE id = $1`,
    [link.orderId]
  )
  const order = orders.rows[0]
  if (!order) return null
  await refreshTelegramLink(pool, gateway, link.consumerId)
  const [merchantName, labels, rows, channels, preferences] = await Promise.all([
    loadMerchantName(pool),
    loadStateLabels(pool, order.state_catalog_version),
    // The order of insertion within a transaction is given by from_status, not by time.
    pool.query<{ to_status: string; occurred_at: Date }>(
      `SELECT to_status, occurred_at FROM order_status_history
        WHERE order_id = $1
        ORDER BY occurred_at, (from_status IS NOT NULL), id
        LIMIT 200`,
      [link.orderId]
    ),
    loadOfferedChannels(pool, link.consumerId),
    loadPreferences(pool, link.consumerId),
  ])
  const history = rows.rows.map((row) => ({
    label: labels.get(row.to_status) ?? row.to_status,
    occurred_at: row.occurred_at.toISOString(),
  }))
  const status = history.at(-1)
  if (!status || !channels) return null

  return {
    merchant_name: merchantName,
    order_reference: order.external_order_id ?? link.orderId,
    status,
    history,
    channels,
    preferences,
  }
}
