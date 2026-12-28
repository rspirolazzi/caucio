import type { Pool, PoolClient } from "pg"
import { loadMerchantName } from "../../lib/merchant-profile"
import { loadStateLabels } from "../order-state-catalog"
import { withTransaction } from "../order-state-transitions"
import { availableChannels, resolveChannels } from "./channel-resolution"
import { loadEnabledChannels } from "./channels"
import { type MerchantEventType, merchantContent, orderContent } from "./content"
import type { DispatchedEventType, OrderEventType } from "./events"
import {
  type DeliveryRequest,
  type DeliveryResult,
  type NotificationChannel,
  type NotificationGatewayClient,
  NotificationGatewayError,
  gatewayClientFromEnv,
} from "./gateway-client"
import { loadPreferences } from "./preferences"
import {
  type OrderCustomer,
  attachConsumer,
  loadMerchantRecipients,
  maskDestination,
  receivesMerchantNotices,
} from "./recipients"
import { forgetTelegramLink } from "./telegram"
import { ensureTrackingLink, trackingConfigFromEnv, trackingUrl } from "./tracking-links"

/** Longer than a request to the gateway, so that a live dispatcher never loses its lease. */
const LEASE = "2 minutes"

/** Minutes to wait after each attempt that failed for a temporary reason. */
const RETRY_MINUTES = [1, 5, 15, 60, 240]
/** An unknown failure can be permanent, so it is retried less. */
const MAX_UNKNOWN_RETRIES = 2

/** Providers usually answer in this time. Later results are read once a minute. */
const FIRST_RESULT_SECONDS = 5
/** A bit less than a minute, so that the job of every minute always finds it due. */
const REPEAT_SECONDS = 50

/** After this many unanswered requests in a row, the rest waits for the next run. */
const MAX_UNAVAILABLE = 3

interface EventRow {
  id: string
  type: DispatchedEventType
  /** Null in the failures of ingestion. */
  order_id: string | null
  occurred_at: Date
}

interface OrderEvent extends EventRow {
  type: OrderEventType
  order_id: string
}

function isOrderEvent(event: EventRow): event is OrderEvent {
  return event.order_id !== null
}

interface DeliveryRow {
  id: string
  event_id: string
  status: "pending" | "sent"
  channel: NotificationChannel
  recipient_type: "consumer" | "merchant"
  recipient_id: string
  attempts: number
  expired: boolean
  type: DispatchedEventType | "channel.test"
  payload: { sales_channel?: string | null; reason?: string }
  occurred_at: Date
  external_order_id: string | null
  canonical_status: string | null
  email: string | null
  phone: string | null
  /** Role of a merchant. Null when the person was removed. */
  role: string | null
  order_id: string | null
  to_status: string | null
  catalog_version: number | null
}

interface OrderDelivery extends DeliveryRow {
  type: OrderEventType
  order_id: string
  to_status: string
  catalog_version: number
}

function log(event: string, fields: Record<string, unknown>): void {
  console.log(JSON.stringify({ event, ...fields }))
}

function logFailure(event: string, id: string | null, error: unknown): void {
  // Only the name and code: the message of a database error can carry contact data.
  const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
  console.error(
    JSON.stringify({ event, tenant_id: process.env.TENANT_ID, id, error: name, code })
  )
}

async function createDelivery(
  client: PoolClient,
  event: EventRow,
  recipient: { type: "consumer" | "merchant"; id: string },
  delivery: {
    channel: NotificationChannel | "none"
    status: "pending" | "disabled" | "unavailable"
    destination?: string | null
    reason?: string
  }
): Promise<void> {
  await client.query(
    `INSERT INTO notification_delivery
       (event_id, recipient_type, recipient_id, channel, status, reason, destination_masked,
        next_attempt_at, expires_at)
     VALUES ($1, $8, $2, $3, $4::varchar, $5, $6,
             CASE WHEN $4::varchar = 'pending' THEN NOW() END,
             $7::timestamptz + interval '24 hours')
     ON CONFLICT (event_id, recipient_type, recipient_id, channel) DO NOTHING`,
    [
      event.id,
      recipient.id,
      delivery.channel,
      delivery.status,
      delivery.reason ?? null,
      delivery.destination ?? null,
      event.occurred_at,
      recipient.type,
    ]
  )
}

/** Always the inbox and, for whoever turned it on, the email. */
async function notifyMerchants(client: PoolClient, event: EventRow): Promise<void> {
  if (event.type === "order.status_changed") return
  for (const { id, email } of await loadMerchantRecipients(client)) {
    const recipient = { type: "merchant", id } as const
    await createDelivery(client, event, recipient, { channel: "in_app", status: "pending" })
    if (email) {
      await createDelivery(client, event, recipient, {
        channel: "email",
        status: "pending",
        destination: maskDestination("email", email),
      })
    }
  }
}

async function notifyConsumer(
  client: PoolClient,
  gateway: NotificationGatewayClient,
  event: OrderEvent
): Promise<void> {
  const enabled = await loadEnabledChannels(client)
  // Asked before any write, so that a slow gateway never holds the row of an order.
  const online = enabled.has("in_app") ? await gateway.isOrderOnline(event.order_id) : false

  const orders = await client.query<{
    channel: string | null
    external_customer: OrderCustomer | null
    notification_consumer_id: string | null
  }>(
    `SELECT channel, external_customer, notification_consumer_id FROM "order" WHERE id = $1`,
    [event.order_id]
  )
  const order = orders.rows[0]
  const consumerId = order
    ? (order.notification_consumer_id ??
      (await attachConsumer(client, {
        id: event.order_id,
        channel: order.channel,
        customer: order.external_customer,
      })))
    : null
  if (!consumerId) {
    await createDelivery(client, event, { type: "consumer", id: event.order_id }, {
      channel: "none",
      status: "unavailable",
      reason: "NO_CHANNEL_AVAILABLE",
    })
    return
  }

  const recipient = { type: "consumer", id: consumerId } as const
  const link = await ensureTrackingLink(client, event.order_id, consumerId)
  const consumers = await client.query<{
    email: string | null
    phone: string | null
    telegram_linked_at: Date | null
  }>(`SELECT email, phone, telegram_linked_at FROM notification_consumer WHERE id = $1`, [
    consumerId,
  ])
  const { email, phone, telegram_linked_at: telegramLinkedAt } = consumers.rows[0]
  const preferences = await loadPreferences(client, consumerId)
  const resolution = resolveChannels({
    eventType: event.type,
    preference: preferences[event.type],
    available: availableChannels(enabled, {
      email,
      phone,
      telegramLinked: telegramLinkedAt !== null,
      hasActiveLink: link.active,
    }),
    online,
  })
  if ("closed" in resolution) {
    await createDelivery(client, event, recipient, {
      channel: "none",
      status: resolution.closed,
      reason: resolution.reason,
    })
    return
  }
  for (const channel of resolution.channels) {
    const destination = channel === "email" ? email : channel === "sms" ? phone : null
    await createDelivery(client, event, recipient, {
      channel,
      status: "pending",
      destination: destination ? maskDestination(channel, destination) : null,
    })
  }
}

/** Create the deliveries of every pending event. Each event has its own transaction. */
async function processEvents(pool: Pool, gateway: NotificationGatewayClient): Promise<void> {
  // An event that fails is skipped in this run, so that it does not block the others.
  const failed: string[] = []
  for (;;) {
    let current: string | null = null
    try {
      const found = await withTransaction(pool, async (client) => {
        const result = await client.query<EventRow>(
          `SELECT id, type, order_id, occurred_at
             FROM notification_event
            WHERE processed_at IS NULL AND type <> 'channel.test' AND id <> ALL ($1::uuid[])
            ORDER BY occurred_at, id
            LIMIT 1
            FOR UPDATE SKIP LOCKED`,
          [failed]
        )
        const event = result.rows[0]
        if (!event) return false
        current = event.id
        if (isOrderEvent(event)) await notifyConsumer(client, gateway, event)
        await notifyMerchants(client, event)
        await client.query(`UPDATE notification_event SET processed_at = NOW() WHERE id = $1`, [
          event.id,
        ])
        return true
      })
      if (!found) return
    } catch (error) {
      logFailure("notification_event_failed", current, error)
      if (!current) return
      failed.push(current)
    }
  }
}

/**
 * Take one due delivery: a pending one to send, or a sent one to read its result. The
 * ones to send go first. A channel test has no date to be sent, so only its result is read.
 */
async function claimDelivery(pool: Pool): Promise<DeliveryRow | undefined> {
  const result = await pool.query<DeliveryRow>(
    `WITH claimed AS (
       UPDATE notification_delivery
          SET lease_until = NOW() + interval '${LEASE}', updated_at = NOW()
        WHERE id = (
          SELECT id FROM notification_delivery
           WHERE status IN ('pending', 'sent')
             AND next_attempt_at <= NOW()
             AND (lease_until IS NULL OR lease_until < NOW())
           ORDER BY status = 'sent', next_attempt_at, created_at
           LIMIT 1
           FOR UPDATE SKIP LOCKED
        )
       RETURNING *
     )
     SELECT claimed.id, claimed.event_id, claimed.status, claimed.channel,
            claimed.recipient_type, claimed.recipient_id, claimed.attempts, claimed.expires_at <= NOW() AS expired,
            event.type, event.to_status, event.catalog_version, event.occurred_at,
            event.order_id, event.payload, o.external_order_id, o.canonical_status,
            COALESCE(consumer.email, person.email) AS email, consumer.phone, person.role
       FROM claimed
       JOIN notification_event event ON event.id = claimed.event_id
       LEFT JOIN "order" o ON o.id = event.order_id
       LEFT JOIN notification_consumer consumer
         ON claimed.recipient_type = 'consumer' AND consumer.id::text = claimed.recipient_id
       LEFT JOIN panel_user person
         ON claimed.recipient_type = 'merchant' AND person.id::text = claimed.recipient_id
        AND person.revoked_at IS NULL`
  )
  return result.rows[0]
}

interface Outcome {
  status: "pending" | "sent" | "delivered" | "failed" | "expired" | "suspended"
  reason?: string | null
  /** When to look at it again. Required for pending and sent. */
  afterSeconds?: number
  /** The next send is a new attempt instead of a repetition of the current one. */
  newAttempt?: boolean
}

async function finish(pool: Pool, delivery: DeliveryRow, outcome: Outcome): Promise<void> {
  const reason = outcome.reason ?? null
  // The conditions discard the outcome of a dispatcher that lost its lease.
  await pool.query(
    `UPDATE notification_delivery
        SET status = $2, reason = $3, lease_until = NULL, updated_at = NOW(),
            next_attempt_at = NOW() + make_interval(secs => $4::double precision),
            attempt_started_at = CASE WHEN $5 THEN NULL ELSE attempt_started_at END
      WHERE id = $1 AND status = $6 AND attempts = $7`,
    [
      delivery.id,
      outcome.status,
      reason,
      outcome.afterSeconds ?? null,
      outcome.newAttempt ?? false,
      delivery.status,
      delivery.attempts,
    ]
  )
  // Still waiting for the provider: nothing new to tell.
  if (outcome.status === "sent" && delivery.status === "sent") return
  log("notification_delivery", {
    tenant_id: process.env.TENANT_ID,
    event_id: delivery.event_id,
    delivery_id: delivery.id,
    order_id: delivery.order_id,
    event_type: delivery.type,
    channel: delivery.channel,
    status: outcome.status,
    attempt: delivery.attempts,
    reason,
  })
}

/** Schedule a new attempt, or close the delivery when there are none left. */
function afterFailure(delivery: DeliveryRow, reason: string, unknown = false): Outcome {
  const retries = unknown ? MAX_UNKNOWN_RETRIES : RETRY_MINUTES.length
  // A channel test has a single attempt.
  if (delivery.type === "channel.test" || delivery.attempts > retries) {
    return { status: "failed", reason }
  }
  return {
    status: "pending",
    reason,
    afterSeconds: RETRY_MINUTES[delivery.attempts - 1] * 60,
    newAttempt: true,
  }
}

async function merchantRequest(
  pool: Pool,
  delivery: DeliveryRow,
  type: MerchantEventType
): Promise<DeliveryRequest> {
  const { channel, email, payload } = delivery
  return {
    delivery_id: delivery.id,
    attempt: delivery.attempts,
    occurred_at: delivery.occurred_at.toISOString(),
    event_type: type,
    channel,
    recipient: {
      kind: "merchant",
      id: delivery.recipient_id,
      ...(channel === "email" && email ? { email } : {}),
    },
    content: merchantContent({
      eventType: type,
      channel,
      merchantName: await loadMerchantName(pool),
      orderReference: delivery.external_order_id ?? delivery.order_id,
      salesChannel: payload.sales_channel ?? null,
      reason: payload.reason ?? null,
    }),
  }
}

async function consumerRequest(pool: Pool, delivery: OrderDelivery): Promise<DeliveryRequest> {
  const config = trackingConfigFromEnv()
  const link = await withTransaction(pool, (client) =>
    ensureTrackingLink(client, delivery.order_id, delivery.recipient_id)
  )
  const states = await loadStateLabels(pool, delivery.catalog_version)
  const { channel, email, phone } = delivery
  return {
    delivery_id: delivery.id,
    attempt: delivery.attempts,
    occurred_at: delivery.occurred_at.toISOString(),
    event_type: delivery.type,
    channel,
    recipient: {
      // The inbox belongs to the order; the other channels, to the consumer.
      kind: channel === "in_app" ? "order" : "consumer",
      id: channel === "in_app" ? delivery.order_id : delivery.recipient_id,
      ...(channel === "email" && email ? { email } : {}),
      ...(channel === "sms" && phone ? { phone } : {}),
    },
    content: orderContent({
      eventType: delivery.type,
      channel,
      merchantName: await loadMerchantName(pool),
      orderReference: delivery.external_order_id ?? delivery.order_id,
      statusLabel: states.get(delivery.to_status) ?? delivery.to_status,
      trackingUrl: config && link.active ? trackingUrl(config, link) : null,
    }),
  }
}

/** Count the attempt before sending it. After a crash the same one is repeated. */
async function startAttempt(pool: Pool, delivery: DeliveryRow): Promise<void> {
  const result = await pool.query<{ attempts: number }>(
    `UPDATE notification_delivery
        SET attempts = attempts + CASE WHEN attempt_started_at IS NULL THEN 1 ELSE 0 END,
            attempt_started_at = COALESCE(attempt_started_at, NOW())
      WHERE id = $1
     RETURNING attempts`,
    [delivery.id]
  )
  delivery.attempts = result.rows[0].attempts
}

/** Each of these returns false when the gateway did not answer. */
async function deliver(
  pool: Pool,
  gateway: NotificationGatewayClient,
  delivery: DeliveryRow
): Promise<boolean> {
  if (delivery.expired) {
    await finish(pool, delivery, { status: "expired", reason: "TTL_EXCEEDED" })
    return true
  }
  const isMerchant = delivery.recipient_type === "merchant"
  if (isMerchant && !receivesMerchantNotices(delivery.role)) {
    await finish(pool, delivery, { status: "failed", reason: "RECIPIENT_REVOKED" })
    return true
  }
  if (
    delivery.type === "order.status_changed" &&
    delivery.canonical_status !== delivery.to_status
  ) {
    await finish(pool, delivery, { status: "expired", reason: "SUPERSEDED" })
    return true
  }
  await startAttempt(pool, delivery)
  try {
    await gateway.send(
      isMerchant
        ? await merchantRequest(pool, delivery, delivery.type as MerchantEventType)
        : await consumerRequest(pool, delivery as OrderDelivery)
    )
  } catch (error) {
    if (!(error instanceof NotificationGatewayError)) throw error
    if (error.kind === "unavailable") {
      await finish(pool, delivery, {
        status: "pending",
        reason: "PROVIDER_UNAVAILABLE",
        afterSeconds: REPEAT_SECONDS,
      })
      return false
    }
    if (error.kind === "transient") {
      await finish(pool, delivery, afterFailure(delivery, error.reason))
    } else {
      const status = error.kind === "suspended" ? "suspended" : "failed"
      await finish(pool, delivery, { status, reason: error.reason })
    }
    return true
  }
  await finish(pool, delivery, { status: "sent", afterSeconds: FIRST_RESULT_SECONDS })
  return true
}

function isTelegramOfConsumer(delivery: DeliveryRow): boolean {
  return delivery.channel === "telegram" && delivery.recipient_type === "consumer"
}

async function readResult(
  pool: Pool,
  gateway: NotificationGatewayClient,
  delivery: DeliveryRow
): Promise<boolean> {
  let result: DeliveryResult | null = null
  let answered = true
  try {
    result = await gateway.getResult(delivery.id, delivery.attempts)
  } catch (error) {
    if (!(error instanceof NotificationGatewayError)) throw error
    answered = false
  }
  const reason = result?.reason ?? "PROVIDER_REJECTED"
  let outcome: Outcome
  switch (result?.status) {
    case "delivered":
      outcome = { status: "delivered" }
      break
    case "failed_permanent":
      outcome = { status: "failed", reason }
      if (isTelegramOfConsumer(delivery) && reason === "INVALID_RECIPIENT") {
        // The page offers to link it again and, until then, the default channels are used.
        await forgetTelegramLink(pool, delivery.recipient_id)
      }
      break
    case "failed_transient":
      outcome = afterFailure(delivery, reason)
      break
    case "failed_unknown":
      outcome = afterFailure(delivery, reason, true)
      break
    default:
      // Never sent again without a known failure: it could arrive twice.
      outcome = delivery.expired
        ? { status: "failed", reason: "RESULT_UNKNOWN" }
        : { status: "sent", afterSeconds: REPEAT_SECONDS }
  }
  await finish(pool, delivery, outcome)
  return answered
}

/**
 * Process what is due now. Several dispatchers can run at the same time. `isWaiting`
 * tells that there is new work: reading results gives way to it.
 */
export async function runDispatch(
  pool: Pool,
  gateway: NotificationGatewayClient,
  isWaiting: () => boolean = () => false
): Promise<{ sent: boolean }> {
  let sent = false
  let unavailable = 0
  await processEvents(pool, gateway)
  while (unavailable < MAX_UNAVAILABLE) {
    const delivery = await claimDelivery(pool)
    if (!delivery) break
    const isSend = delivery.status === "pending"
    try {
      const answered = isSend
        ? await deliver(pool, gateway, delivery)
        : await readResult(pool, gateway, delivery)
      unavailable = answered ? 0 : unavailable + 1
      sent ||= isSend && answered
    } catch (error) {
      // The lease expires and another run repeats the same attempt.
      logFailure("notification_delivery_failed", delivery.id, error)
    }
    if (!isSend && isWaiting()) break
  }
  return { sent }
}

/** Tell how much is waiting to be sent. Nothing is logged when there is no work. */
export async function logPending(pool: Pool): Promise<void> {
  const result = await pool.query<{ pending: number; oldest_seconds: number }>(
    `SELECT count(*)::int AS pending,
            extract(epoch FROM NOW() - min(waiting.occurred_at))::int AS oldest_seconds
       FROM (
         SELECT event.occurred_at
           FROM notification_delivery delivery
           JOIN notification_event event ON event.id = delivery.event_id
          WHERE delivery.status = 'pending' AND event.type <> 'channel.test'
         UNION ALL
         SELECT occurred_at FROM notification_event
          WHERE processed_at IS NULL AND type <> 'channel.test'
       ) waiting`
  )
  const { pending, oldest_seconds } = result.rows[0]
  if (pending === 0) return
  log("notification_pending", { tenant_id: process.env.TENANT_ID, pending, oldest_seconds })
}

let running: Promise<void> | null = null
let again = false
let resultTimer: NodeJS.Timeout | undefined

/**
 * Dispatch in the background. It never rejects. Calls made while it runs are joined
 * into one more run. Without a gateway the events wait in the database.
 */
export function wakeDispatcher(
  pool: Pool,
  gateway: NotificationGatewayClient | null = gatewayClientFromEnv()
): Promise<void> {
  if (!gateway) return Promise.resolve()
  again = true
  running ??= (async () => {
    try {
      while (again) {
        again = false
        const { sent } = await runDispatch(pool, gateway, () => again)
        if (sent) {
          clearTimeout(resultTimer)
          const wait = (FIRST_RESULT_SECONDS + 1) * 1000
          resultTimer = setTimeout(() => void wakeDispatcher(pool, gateway), wait).unref()
        }
      }
    } catch (error) {
      logFailure("notification_dispatch_failed", null, error)
    } finally {
      running = null
    }
  })()
  return running
}
