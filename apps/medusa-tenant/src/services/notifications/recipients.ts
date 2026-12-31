import { createHash } from "node:crypto"
import type { PoolClient } from "pg"
import type { NotificationChannel } from "./gateway-client"

// Sales channels can hide part of the address with asterisks; that is not a destination.
const EMAIL = /^[^\s@<>,;"*]+@[^\s@<>,;"*]+\.[^\s@<>,;".*]{2,}$/
const PHONE = /^\+[1-9][0-9]{6,14}$/
const TELEGRAM_CHAT = /^(-?[0-9]{1,20}|@[A-Za-z0-9_]{4,31})$/

function mask(value: string): string {
  return `${value.slice(0, 1)}***`
}

/** Null when the value is not a valid destination for the channel. */
export function normalizeDestination(channel: NotificationChannel, value: string): string | null {
  const trimmed = value.trim()
  if (channel === "email") return trimmed.length <= 255 && EMAIL.test(trimmed) ? trimmed : null
  if (channel === "sms") {
    const phone = trimmed.replace(/[\s().-]/g, "")
    return PHONE.test(phone) ? phone : null
  }
  if (channel === "telegram") return TELEGRAM_CHAT.test(trimmed) ? trimmed : null
  return null
}

/** The only form of a destination that can be stored in a delivery or logged. */
export function maskDestination(channel: NotificationChannel, value: string): string {
  if (channel === "email") {
    const at = value.lastIndexOf("@")
    return `${mask(value)}${value.slice(at)}`.slice(0, 128)
  }
  return `***${value.slice(-2)}`
}

export interface OrderCustomer {
  external_id?: unknown
  email?: unknown
  phone?: unknown
}

function text(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value).trim() : ""
}

/**
 * The first available identifier decides who the consumer is. It always includes the
 * sales channel: joining people of different channels could expose orders of others.
 */
export function identityKey(
  orderId: string,
  salesChannel: string | null,
  customer: OrderCustomer | null
): string {
  const externalId = text(customer?.external_id)
  const email = normalizeDestination("email", text(customer?.email))
  const phone = normalizeDestination("sms", text(customer?.phone))
  const identity = externalId
    ? ["external", salesChannel, externalId]
    : email
      ? ["email", salesChannel, email.toLowerCase()]
      : phone
        ? ["phone", salesChannel, phone]
        : ["order", orderId]
  return createHash("sha256").update(JSON.stringify(identity)).digest("hex")
}

/**
 * Link the order to its consumer and keep the last valid contact. An order never
 * changes consumer. It must run inside a transaction, because it locks the order.
 *
 * With `onlyIdentified`, it does not create one for a real channel that hides its buyer: there is
 * nobody to notify. The merchant can still share a link, and then the order needs its consumer.
 */
export async function attachConsumer(
  client: PoolClient,
  order: { id: string; channel: string | null; customer: OrderCustomer | null },
  { onlyIdentified = false } = {}
): Promise<string | null> {
  const email = normalizeDestination("email", text(order.customer?.email))
  const phone = normalizeDestination("sms", text(order.customer?.phone))
  const locked = await client.query<{
    notification_consumer_id: string | null
    channel_contract: string | null
  }>(
    `SELECT notification_consumer_id, channel_contract FROM "order" WHERE id = $1 FOR UPDATE`,
    [order.id]
  )
  const current = locked.rows[0]?.notification_consumer_id
  if (current) {
    if (email || phone) {
      await client.query(
        `UPDATE notification_consumer
            SET email = COALESCE($2, email), phone = COALESCE($3, phone), updated_at = NOW()
          WHERE id = $1`,
        [current, email, phone]
      )
    }
    return current
  }
  const identified = Boolean(email || phone || text(order.customer?.external_id))
  if (onlyIdentified && locked.rows[0]?.channel_contract && !identified) return null
  const saved = await client.query<{ id: string }>(
    `INSERT INTO notification_consumer (identity_key, email, phone)
     VALUES ($1, $2, $3)
     ON CONFLICT (identity_key) DO UPDATE SET
       email = COALESCE(EXCLUDED.email, notification_consumer.email),
       phone = COALESCE(EXCLUDED.phone, notification_consumer.phone),
       updated_at = NOW()
     RETURNING id`,
    [identityKey(order.id, order.channel, order.customer), email, phone]
  )
  const consumerId = saved.rows[0]?.id
  if (!consumerId) return null
  await client.query(`UPDATE "order" SET notification_consumer_id = $2 WHERE id = $1`, [
    order.id,
    consumerId,
  ])
  return consumerId
}

export const MERCHANT_ROLES = ["admin", "write"]

/** Checked again before each attempt: the person can change role or be revoked after the event. */
export function receivesMerchantNotices(role: string | null): boolean {
  return role !== null && MERCHANT_ROLES.includes(role)
}

export interface MerchantRecipient {
  id: string
  email: string
}

/** Who turned on the email and has a valid address. */
export async function loadMerchantRecipients(client: PoolClient): Promise<MerchantRecipient[]> {
  const result = await client.query<MerchantRecipient>(
    `SELECT person.id, person.email
       FROM panel_user person
       JOIN panel_user_notification_preference preference
         ON preference.panel_user_id = person.id AND preference.email_enabled
      WHERE person.role = ANY ($1) AND person.revoked_at IS NULL
      ORDER BY person.created_at, person.id`,
    [MERCHANT_ROLES]
  )
  return result.rows.flatMap(({ id, email }) => {
    const valid = normalizeDestination("email", email)
    return valid ? [{ id, email: valid }] : []
  })
}
