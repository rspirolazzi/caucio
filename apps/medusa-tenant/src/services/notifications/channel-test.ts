import { randomUUID } from "node:crypto"
import type { Pool } from "pg"
import labels from "../../i18n/es-AR.json"
import { NotificationChannelError, isChannelConfigured, requireGateway } from "./channels"
import {
  type DeliveryRequest,
  type DeliveryResult,
  type NotificationChannel,
  type NotificationGatewayClient,
  NotificationGatewayError,
} from "./gateway-client"
import { maskDestination, normalizeDestination } from "./recipients"

export type ChannelTestStatus = "sent" | "delivered" | "failed" | "suspended"

export interface ChannelTestResult {
  delivery_id: string
  status: ChannelTestStatus
  reason: string | null
}

export interface ChannelTestInput {
  channel: NotificationChannel
  destination: string
  actorId: string
  /** How long to wait for the result of the provider. */
  waitMs?: number
}

type Outcome = Pick<ChannelTestResult, "status" | "reason">

async function send(
  client: NotificationGatewayClient,
  request: DeliveryRequest
): Promise<Outcome> {
  try {
    await client.send(request)
    return { status: "sent", reason: null }
  } catch (error) {
    if (!(error instanceof NotificationGatewayError)) throw error
    if (error.kind === "suspended") return { status: "suspended", reason: error.code }
    if (error.kind === "unavailable") return { status: "failed", reason: "PROVIDER_UNAVAILABLE" }
    return { status: "failed", reason: error.reason }
  }
}

async function waitForResult(
  client: NotificationGatewayClient,
  deliveryId: string,
  waitMs: number
): Promise<Outcome> {
  const deadline = Date.now() + waitMs
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, Math.min(500, waitMs)))
    let result: DeliveryResult | null
    try {
      result = await client.getResult(deliveryId, 1)
    } catch {
      continue
    }
    if (result?.status === "delivered") return { status: "delivered", reason: null }
    // A test has a single attempt, so a transient failure is also final.
    if (result && result.status !== "pending") {
      return { status: "failed", reason: result.reason ?? "PROVIDER_REJECTED" }
    }
  }
  return { status: "sent", reason: null }
}

/** Send one test, without retries, and record it with a masked destination. */
export async function testChannel(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  input: ChannelTestInput
): Promise<ChannelTestResult> {
  const { channel, actorId } = input
  const client = requireGateway(gateway)
  // The in-app test always goes to the inbox of the person who asked for it.
  const destination = channel === "in_app" ? null : normalizeDestination(channel, input.destination)
  if (channel !== "in_app" && destination === null) {
    throw new NotificationChannelError(422, "INVALID_RECIPIENT", "The destination is not valid")
  }
  if (!(await isChannelConfigured(pool, channel))) {
    throw new NotificationChannelError(
      409,
      "CHANNEL_NOT_CONFIGURED",
      "The channel has no credentials"
    )
  }

  // next_attempt_at stays null: the dispatcher must never pick up a test to send it again.
  const created = await pool.query<{ id: string; occurred_at: Date }>(
    `WITH event AS (
       INSERT INTO notification_event (type, dedupe_key, processed_at)
       VALUES ('channel.test', $1, NOW())
       RETURNING id, occurred_at
     ), delivery AS (
       INSERT INTO notification_delivery
         (event_id, recipient_type, recipient_id, channel, attempts, expires_at, destination_masked)
       SELECT id, 'merchant', $2, $3, 1, occurred_at + interval '24 hours', $4 FROM event
       RETURNING id
     )
     SELECT delivery.id, event.occurred_at FROM delivery, event`,
    [
      `test:${randomUUID()}`,
      actorId,
      channel,
      destination === null ? null : maskDestination(channel, destination),
    ]
  )
  const { id, occurred_at: occurredAt } = created.rows[0]

  let outcome = await send(client, {
    delivery_id: id,
    attempt: 1,
    occurred_at: new Date(occurredAt).toISOString(),
    event_type: "channel.test",
    channel,
    recipient: {
      kind: "merchant",
      id: actorId,
      ...(channel === "email" ? { email: destination as string } : {}),
      ...(channel === "sms" ? { phone: destination as string } : {}),
      ...(channel === "telegram" ? { telegram_chat_id: destination as string } : {}),
    },
    content: {
      subject: labels["notification.channel_test.subject"],
      body: labels["notification.channel_test.body"],
    },
  })
  if (outcome.status === "sent") outcome = await waitForResult(client, id, input.waitMs ?? 10_000)

  // If the result is still unknown, the dispatcher asks for it later.
  await pool.query(
    `UPDATE notification_delivery
        SET status = $2::varchar, reason = $3, updated_at = NOW(),
            next_attempt_at = CASE WHEN $2::varchar = 'sent' THEN NOW() + interval '1 minute' END
      WHERE id = $1`,
    [id, outcome.status, outcome.reason]
  )
  return { delivery_id: id, ...outcome }
}
