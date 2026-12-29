import { createHmac, timingSafeEqual } from "node:crypto"
import type { Pool, PoolClient } from "pg"
import { withTransaction } from "../order-state-transitions"
import { NotificationChannelError } from "./channels"
import { type OrderCustomer, attachConsumer } from "./recipients"

export interface TrackingLink {
  id: string
  version: number
  /** False when it was revoked or it expired. */
  active: boolean
  expires_at: Date | null
}

export interface TrackingLinkConfig {
  baseUrl: string
  slug: string
  secret: string
}

const TOKEN = /^([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.([A-Za-z0-9_-]{43})$/

/** Null while the platform has not configured the tracking page. */
export function trackingConfigFromEnv(): TrackingLinkConfig | null {
  const baseUrl = process.env.TRACKING_BASE_URL?.replace(/\/$/, "")
  const slug = process.env.TENANT_SLUG
  const secret = process.env.TRACKING_LINK_SECRET
  return baseUrl && slug && secret ? { baseUrl, slug, secret } : null
}

/** For who asks for a link, instead of sending a notification that can go without it. */
export function requireTrackingConfig(): TrackingLinkConfig {
  const config = trackingConfigFromEnv()
  if (!config) {
    throw new NotificationChannelError(
      503,
      "TRACKING_NOT_CONFIGURED",
      "The tracking page is not configured"
    )
  }
  return config
}

function signature(secret: string, id: string, version: number): Buffer {
  return createHmac("sha256", secret).update(`${id}:${version}`).digest()
}

/** The token is derived, so the same link gives the same token and nothing is stored. */
export function trackingToken(secret: string, link: Pick<TrackingLink, "id" | "version">): string {
  return `${link.id}.${signature(secret, link.id, link.version).toString("base64url")}`
}

/** The token goes in the fragment, which browsers never send to a server. */
export function trackingUrl(config: TrackingLinkConfig, link: Pick<TrackingLink, "id" | "version">): string {
  return `${config.baseUrl}/${encodeURIComponent(config.slug)}#${trackingToken(config.secret, link)}`
}

/** If the order is closed, make its link expire 30 days after that. */
export async function closeTrackingLink(client: PoolClient, orderId: string): Promise<void> {
  await client.query(
    `UPDATE tracking_link link
        SET expires_at = closed.occurred_at + interval '30 days', updated_at = NOW()
       FROM (
         SELECT history.order_id, max(history.occurred_at) AS occurred_at
           FROM "order" o
           JOIN order_state_definition state
             ON state.catalog_version = o.state_catalog_version
            AND state.code = o.canonical_status AND state.is_terminal
           JOIN order_status_history history
             ON history.order_id = o.id AND history.to_status = o.canonical_status
          WHERE o.id = $1
          GROUP BY history.order_id
       ) closed
      WHERE link.order_id = closed.order_id AND link.expires_at IS NULL`,
    [orderId]
  )
}

function orderNotFound(): NotificationChannelError {
  return new NotificationChannelError(404, "ORDER_NOT_FOUND", "The order does not exist")
}

/** One link per order. A revoked link is not replaced here. */
export async function ensureTrackingLink(
  client: PoolClient,
  orderId: string,
  consumerId: string
): Promise<TrackingLink> {
  await client.query(
    `INSERT INTO tracking_link (order_id, consumer_id) VALUES ($1, $2)
     ON CONFLICT (order_id) DO NOTHING`,
    [orderId, consumerId]
  )
  await closeTrackingLink(client, orderId)
  const result = await client.query<TrackingLink>(
    `SELECT id, version, expires_at,
            revoked_at IS NULL AND (expires_at IS NULL OR expires_at > NOW()) AS active
       FROM tracking_link WHERE order_id = $1`,
    [orderId]
  )
  return result.rows[0]
}

/** The link that the merchant shares. A revoked one is replaced; one that expired is not. */
export async function issueTrackingLink(
  pool: Pool,
  config: TrackingLinkConfig,
  orderId: string
): Promise<{ url: string; expires_at: string | null }> {
  return withTransaction(pool, async (client) => {
    const orders = await client.query<{
      channel: string | null
      external_customer: OrderCustomer | null
    }>(`SELECT channel, external_customer FROM "order" WHERE id = $1`, [orderId])
    const order = orders.rows[0]
    const consumerId = order
      ? await attachConsumer(client, {
          id: orderId,
          channel: order.channel,
          customer: order.external_customer,
        })
      : null
    if (!consumerId) throw orderNotFound()
    await ensureTrackingLink(client, orderId, consumerId)
    await client.query(
      `UPDATE tracking_link
          SET version = version + 1, revoked_at = NULL, updated_at = NOW()
        WHERE order_id = $1 AND revoked_at IS NOT NULL`,
      [orderId]
    )
    const link = await ensureTrackingLink(client, orderId, consumerId)
    if (!link.active) {
      throw new NotificationChannelError(410, "LINK_UNAVAILABLE", "The link of the order expired")
    }
    return {
      url: trackingUrl(config, link),
      expires_at: link.expires_at?.toISOString() ?? null,
    }
  })
}

/** Notifications go without a link until the merchant asks for another one. */
export async function revokeTrackingLink(pool: Pool, orderId: string): Promise<void> {
  const orders = await pool.query(`SELECT 1 FROM "order" WHERE id = $1`, [orderId])
  if (!orders.rows[0]) throw orderNotFound()
  await pool.query(
    `UPDATE tracking_link SET revoked_at = NOW(), updated_at = NOW()
      WHERE order_id = $1 AND revoked_at IS NULL`,
    [orderId]
  )
}

/** Null for any unusable token, without telling why. */
export async function resolveTrackingToken(
  pool: Pool,
  secret: string,
  token: unknown
): Promise<{ orderId: string; consumerId: string } | null> {
  const parts = typeof token === "string" ? TOKEN.exec(token) : null
  if (!parts) return null
  const [, id, provided] = parts
  const result = await pool.query<{
    order_id: string
    consumer_id: string
    version: number
    active: boolean
  }>(
    `SELECT order_id, consumer_id, version,
            revoked_at IS NULL AND (expires_at IS NULL OR expires_at > NOW()) AS active
       FROM tracking_link WHERE id = $1`,
    [id]
  )
  const link = result.rows[0]
  // Compared also without a link, so that the time does not reveal which ones exist.
  const expected = signature(secret, id, link?.version ?? 0)
  const received = Buffer.from(provided, "base64url")
  const valid = received.length === expected.length && timingSafeEqual(received, expected)
  if (!valid || !link?.active) return null
  return { orderId: link.order_id, consumerId: link.consumer_id }
}
