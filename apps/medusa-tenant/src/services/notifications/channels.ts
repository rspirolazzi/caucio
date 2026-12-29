import type { Pool, PoolClient } from "pg"
import {
  type CredentialChannel,
  type NotificationChannel,
  type NotificationGatewayClient,
  NotificationGatewayError,
} from "./gateway-client"

export const NOTIFICATION_CHANNELS = ["in_app", "email", "sms", "telegram"] as const

export interface ChannelView {
  channel: NotificationChannel
  is_configured: boolean
  is_enabled: boolean
  sender: string | null
  updated_at: string | null
}

interface ChannelRow {
  channel: NotificationChannel
  is_configured: boolean
  is_enabled: boolean
  config_public: { sender?: unknown } | null
  updated_at: Date | string
}

export class NotificationChannelError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = "NotificationChannelError"
    this.status = status
    this.code = code
  }
}

const COLUMNS = "channel, is_configured, is_enabled, config_public, updated_at"

export function parseChannel(value: unknown): NotificationChannel {
  const channel = NOTIFICATION_CHANNELS.find((item) => item === value)
  if (!channel) throw new NotificationChannelError(422, "INVALID_CHANNEL", "Unknown channel")
  return channel
}

export function requireGateway(
  gateway: NotificationGatewayClient | null
): NotificationGatewayClient {
  if (!gateway) {
    throw new NotificationChannelError(
      503,
      "PROVIDER_UNAVAILABLE",
      "Notifications are not enabled for this tenant"
    )
  }
  return gateway
}

function credentialChannel(channel: NotificationChannel): CredentialChannel {
  if (channel === "in_app") {
    throw new NotificationChannelError(
      422,
      "CREDENTIALS_NOT_SUPPORTED",
      "The in-app channel does not use credentials"
    )
  }
  return channel
}

function toView(channel: NotificationChannel, row: ChannelRow | undefined): ChannelView {
  const sender = row?.config_public?.sender
  return {
    channel,
    is_configured: row?.is_configured ?? false,
    is_enabled: row?.is_enabled ?? false,
    sender: typeof sender === "string" ? sender : null,
    updated_at: row ? new Date(row.updated_at).toISOString() : null,
  }
}

export function fromGateway(error: unknown): unknown {
  if (!(error instanceof NotificationGatewayError)) return error
  switch (error.kind) {
    case "suspended":
      return new NotificationChannelError(409, error.code, "The tenant is suspended")
    case "permanent":
      return new NotificationChannelError(422, error.code, "The operation is not valid")
    case "transient":
      return new NotificationChannelError(502, error.code, "The provider rejected the operation")
    default:
      return new NotificationChannelError(
        503,
        "PROVIDER_UNAVAILABLE",
        "The notification service is unavailable"
      )
  }
}

export async function listChannels(pool: Pool): Promise<ChannelView[]> {
  const result = await pool.query<ChannelRow>(`SELECT ${COLUMNS} FROM notification_channel`)
  return NOTIFICATION_CHANNELS.map((channel) =>
    toView(
      channel,
      result.rows.find((row) => row.channel === channel)
    )
  )
}

/** Channels that can be offered to a consumer or used to send. */
export async function loadEnabledChannels(
  client: Pool | PoolClient
): Promise<Set<NotificationChannel>> {
  const result = await client.query<{ channel: NotificationChannel }>(
    `SELECT channel FROM notification_channel WHERE is_configured AND is_enabled`
  )
  return new Set(result.rows.map((row) => row.channel))
}

export async function isChannelConfigured(
  pool: Pool,
  channel: NotificationChannel
): Promise<boolean> {
  const result = await pool.query(
    `SELECT 1 FROM notification_channel WHERE channel = $1 AND is_configured`,
    [channel]
  )
  return result.rows.length > 0
}

export async function setChannelEnabled(
  database: Pool | PoolClient,
  channel: NotificationChannel,
  enabled: boolean,
  actorId: string
): Promise<ChannelView> {
  const result = await database.query<ChannelRow>(
    `UPDATE notification_channel
        SET is_enabled = $2, updated_by = $3, updated_at = NOW()
      WHERE channel = $1 AND (is_configured OR NOT $2)
      RETURNING ${COLUMNS}`,
    [channel, enabled, actorId]
  )
  if (!result.rows[0] && enabled) {
    throw new NotificationChannelError(
      422,
      "CHANNEL_NOT_CONFIGURED",
      "The channel has no credentials"
    )
  }
  return toView(channel, result.rows[0])
}

/**
 * Forward the credentials to the gateway and keep only public data. If saving here
 * fails after the gateway accepted them, repeating the request is safe.
 */
export async function saveCredentials(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  channel: NotificationChannel,
  credentials: unknown,
  actorId: string
): Promise<ChannelView> {
  const target = credentialChannel(channel)
  const client = requireGateway(gateway)
  let sender: string | undefined
  try {
    sender = (await client.putCredentials(target, actorId, credentials)).sender
  } catch (error) {
    throw fromGateway(error)
  }
  // A new channel starts enabled. A rotation keeps the choice of the merchant.
  const result = await pool.query<ChannelRow>(
    `INSERT INTO notification_channel
       (channel, is_configured, is_enabled, config_public, updated_by, updated_at)
     VALUES ($1, true, true, $2::jsonb, $3, NOW())
     ON CONFLICT (channel) DO UPDATE SET
       is_enabled = notification_channel.is_enabled OR NOT notification_channel.is_configured,
       is_configured = true,
       config_public = EXCLUDED.config_public,
       updated_by = EXCLUDED.updated_by,
       updated_at = NOW()
     RETURNING ${COLUMNS}`,
    [channel, JSON.stringify(sender ? { sender } : {}), actorId]
  )
  return toView(channel, result.rows[0])
}

export async function deleteCredentials(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  channel: NotificationChannel,
  actorId: string
): Promise<void> {
  const target = credentialChannel(channel)
  const client = requireGateway(gateway)
  try {
    await client.deleteCredentials(target, actorId)
  } catch (error) {
    throw fromGateway(error)
  }
  await pool.query(
    `UPDATE notification_channel
        SET is_configured = false, is_enabled = false, config_public = '{}'::jsonb,
            updated_by = $2, updated_at = NOW()
      WHERE channel = $1`,
    [channel, actorId]
  )
  // Consumers have to start a conversation with the next bot.
  if (channel === "telegram") {
    await pool.query(
      `UPDATE notification_consumer
          SET telegram_linked_at = NULL, telegram_link_requested_at = NULL
        WHERE telegram_linked_at IS NOT NULL OR telegram_link_requested_at IS NOT NULL`
    )
  }
}
