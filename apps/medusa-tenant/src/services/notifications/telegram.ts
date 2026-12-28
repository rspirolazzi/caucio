import type { Pool } from "pg"
import {
  NotificationChannelError,
  fromGateway,
  loadEnabledChannels,
  requireGateway,
} from "./channels"
import { type NotificationGatewayClient, NotificationGatewayError } from "./gateway-client"

/** A bit longer than the 10 minutes that Novu keeps a link. */
const LINK_LIFETIME = "15 minutes"

/**
 * Whether the consumer linked Telegram. The gateway is only asked while a link that was
 * requested can still be used, because it is asked every time the page is opened.
 */
export async function refreshTelegramLink(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  consumerId: string
): Promise<boolean> {
  const result = await pool.query<{ linked: boolean; requested: boolean }>(
    `SELECT telegram_linked_at IS NOT NULL AS linked,
            telegram_link_requested_at IS NOT NULL AS requested
       FROM notification_consumer WHERE id = $1`,
    [consumerId]
  )
  const consumer = result.rows[0]
  if (!consumer || consumer.linked || !consumer.requested || !gateway) {
    return consumer?.linked ?? false
  }
  let linked: boolean
  try {
    linked = await gateway.isTelegramLinked(consumerId)
  } catch (error) {
    if (!(error instanceof NotificationGatewayError)) throw error
    return false
  }
  await pool.query(
    linked
      ? `UPDATE notification_consumer
            SET telegram_linked_at = NOW(), telegram_link_requested_at = NULL, updated_at = NOW()
          WHERE id = $1`
      : `UPDATE notification_consumer SET telegram_link_requested_at = NULL
          WHERE id = $1 AND telegram_link_requested_at < NOW() - interval '${LINK_LIFETIME}'`,
    [consumerId]
  )
  return linked
}

/** The address that links the consumer with the bot of the merchant. */
export async function requestTelegramLink(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  consumerId: string
): Promise<{ url: string }> {
  if (!(await loadEnabledChannels(pool)).has("telegram")) {
    throw new NotificationChannelError(409, "CHANNEL_NOT_CONFIGURED", "Telegram is not available")
  }
  const client = requireGateway(gateway)
  if (await refreshTelegramLink(pool, client, consumerId)) {
    throw new NotificationChannelError(409, "ALREADY_LINKED", "Telegram is already linked")
  }
  let url: string
  try {
    url = (await client.createTelegramLink(consumerId)).url
  } catch (error) {
    throw fromGateway(error)
  }
  await pool.query(
    `UPDATE notification_consumer
        SET telegram_link_requested_at = NOW(), updated_at = NOW()
      WHERE id = $1`,
    [consumerId]
  )
  return { url }
}

/** The chat stopped working: the consumer blocked the bot, or the merchant changed it. */
export async function forgetTelegramLink(pool: Pool, consumerId: string): Promise<void> {
  await pool.query(
    `UPDATE notification_consumer
        SET telegram_linked_at = NULL, telegram_link_requested_at = NULL, updated_at = NOW()
      WHERE id = $1`,
    [consumerId]
  )
}
