import type { Pool, PoolClient } from "pg"
import { withTransaction } from "../order-state-transitions"
import { availableChannels } from "./channel-resolution"
import { NOTIFICATION_CHANNELS, NotificationChannelError, loadEnabledChannels } from "./channels"
import type { OrderEventType } from "./events"
import type { NotificationChannel } from "./gateway-client"

const EVENTS = ["order.created", "order.status_changed", "order.cancelled"] as const

/** An empty list disables the event. A missing event uses the default channels. */
export type Preferences = Partial<Record<OrderEventType, NotificationChannel[]>>

export interface OfferedChannel {
  channel: NotificationChannel
  needs_linking: boolean
}

/** Channels that a consumer with a valid link can choose. Null if there is no consumer. */
export async function loadOfferedChannels(
  client: Pool | PoolClient,
  consumerId: string
): Promise<OfferedChannel[] | null> {
  const consumers = await client.query<{
    email: string | null
    phone: string | null
    telegram_linked: boolean
  }>(
    `SELECT email, phone, telegram_linked_at IS NOT NULL AS telegram_linked
       FROM notification_consumer WHERE id = $1`,
    [consumerId]
  )
  const consumer = consumers.rows[0]
  if (!consumer) return null
  const available = availableChannels(await loadEnabledChannels(client), {
    email: consumer.email,
    phone: consumer.phone,
    // Telegram is offered also before linking it.
    telegramLinked: true,
    hasActiveLink: true,
  })
  return [...available].map((channel) => ({
    channel,
    needs_linking: channel === "telegram" && !consumer.telegram_linked,
  }))
}

export async function loadPreferences(
  client: Pool | PoolClient,
  consumerId: string
): Promise<Preferences> {
  const result = await client.query<{ event_type: OrderEventType; channels: NotificationChannel[] }>(
    `SELECT event_type, channels FROM notification_consumer_preference WHERE consumer_id = $1`,
    [consumerId]
  )
  return Object.fromEntries(result.rows.map((row) => [row.event_type, row.channels]))
}

function parsePreferences(body: unknown): Preferences {
  const invalid = new NotificationChannelError(
    422,
    "VALIDATION_ERROR",
    "The preferences are not valid"
  )
  if (typeof body !== "object" || body === null || Array.isArray(body)) throw invalid
  const entries = Object.entries(body).map(([key, channels]) => {
    const event = EVENTS.find((item) => item === key)
    if (
      !event ||
      !Array.isArray(channels) ||
      new Set(channels).size !== channels.length ||
      !channels.every((channel) => NOTIFICATION_CHANNELS.includes(channel))
    ) {
      throw invalid
    }
    return [event, channels as NotificationChannel[]]
  })
  return Object.fromEntries(entries)
}

/** Replace every preference of the consumer. They apply to the events processed from now on. */
export async function savePreferences(
  pool: Pool,
  consumerId: string,
  body: unknown
): Promise<Preferences> {
  const next = parsePreferences(body)
  return withTransaction(pool, async (client) => {
    await client.query(`SELECT 1 FROM notification_consumer WHERE id = $1 FOR UPDATE`, [consumerId])
    const offered = (await loadOfferedChannels(client, consumerId)) ?? []
    const saved = await loadPreferences(client, consumerId)
    for (const [event, channels] of Object.entries(next) as [OrderEventType, NotificationChannel[]][]) {
      for (const channel of channels) {
        const isAvailable = offered.some((item) => item.channel === channel && !item.needs_linking)
        // A choice that stopped being available can stay: it works again if the channel returns.
        if (!isAvailable && !saved[event]?.includes(channel)) {
          throw new NotificationChannelError(
            422,
            "CHANNEL_NOT_AVAILABLE",
            `The channel ${channel} is not available`
          )
        }
      }
    }
    await client.query(`DELETE FROM notification_consumer_preference WHERE consumer_id = $1`, [
      consumerId,
    ])
    for (const [event, channels] of Object.entries(next)) {
      await client.query(
        `INSERT INTO notification_consumer_preference (consumer_id, event_type, channels)
         VALUES ($1, $2, $3)`,
        [consumerId, event, channels]
      )
    }
    return next
  })
}
