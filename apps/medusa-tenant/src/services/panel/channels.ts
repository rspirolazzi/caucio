import type { Pool } from "pg"
import { type PanelAction, recordActivity } from "../../lib/panel-activity"
import type { PanelContext } from "../../lib/panel-routes"
import type { PanelSession } from "../../lib/panel-session"
import { withTransaction } from "../order-state-transitions"
import { type ChannelTestResult, testChannel } from "../notifications/channel-test"
import {
  type ChannelView,
  deleteCredentials,
  listChannels,
  NotificationChannelError,
  parseChannel,
  saveCredentials,
  setChannelEnabled,
} from "../notifications/channels"
import { type DeliveryFilters, type DeliveryView, listDeliveries } from "../notifications/deliveries"
import { type CredentialChannel, gatewayClientFromEnv } from "../notifications/gateway-client"

type Context = Pick<PanelContext, "reference"> & { pool: Pool; session: PanelSession }

/** The application waits 15 seconds, and the test has to be sent before. */
const TEST_WAIT_MS = 8_000

/** The inbox of the buyer is not offered: it has no credentials and still waits for Novu. */
export function readChannel(value: unknown): CredentialChannel {
  const channel = parseChannel(value)
  if (channel === "in_app") {
    throw new NotificationChannelError(422, "INVALID_CHANNEL", "Unknown channel")
  }
  return channel
}

export async function listBuyerChannels(pool: Pool): Promise<ChannelView[]> {
  return (await listChannels(pool)).filter(({ channel }) => channel !== "in_app")
}

/** Records what was not done. Neither the credentials nor a destination are ever in it. */
async function attempt<T>(
  { pool, session, reference }: Context,
  action: PanelAction,
  channel: CredentialChannel,
  change: () => Promise<T>
): Promise<T> {
  try {
    return await change()
  } catch (error) {
    if (error instanceof NotificationChannelError) {
      await recordActivity(pool, {
        actorId: session.user.id,
        action,
        target: channel,
        result: error.status < 500 ? "rejected" : "failed",
        // It can come from the gateway.
        errorCode: error.code.slice(0, 64),
        reference,
      })
    }
    throw error
  }
}

export function pauseOrResume(
  context: Context,
  channel: CredentialChannel,
  enabled: boolean
): Promise<ChannelView> {
  const { pool, session, reference } = context
  const action = enabled ? "channel.enabled" : "channel.disabled"
  const actorId = session.user.id
  return attempt(context, action, channel, () =>
    withTransaction(pool, async (client) => {
      const saved = await setChannelEnabled(client, channel, enabled, actorId)
      await recordActivity(client, { actorId, action, target: channel, result: "succeeded", reference })
      return saved
    })
  )
}

// The credentials live in another service, so these are recorded when it has answered.

export function replaceCredentials(
  context: Context,
  channel: CredentialChannel,
  credentials: Record<string, unknown>
): Promise<ChannelView> {
  const { pool, session, reference } = context
  const action = "channel.credentials_saved"
  const actorId = session.user.id
  return attempt(context, action, channel, async () => {
    const saved = await saveCredentials(pool, gatewayClientFromEnv(), channel, credentials, actorId)
    await recordActivity(pool, { actorId, action, target: channel, result: "succeeded", reference })
    return saved
  })
}

export function removeCredentials(context: Context, channel: CredentialChannel): Promise<void> {
  const { pool, session, reference } = context
  const action = "channel.credentials_deleted"
  const actorId = session.user.id
  return attempt(context, action, channel, async () => {
    await deleteCredentials(pool, gatewayClientFromEnv(), channel, actorId)
    await recordActivity(pool, { actorId, action, target: channel, result: "succeeded", reference })
  })
}

export function sendTest(
  context: Context,
  channel: CredentialChannel,
  destination: string
): Promise<ChannelTestResult> {
  const { pool, session, reference } = context
  const action = "channel.tested"
  const actorId = session.user.id
  return attempt(context, action, channel, async () => {
    const tested = await testChannel(pool, gatewayClientFromEnv(), {
      channel, destination, actorId, waitMs: TEST_WAIT_MS,
    })
    const arrived = tested.status === "sent" || tested.status === "delivered"
    await recordActivity(pool, {
      actorId,
      action,
      target: channel,
      result: arrived ? "succeeded" : "failed",
      errorCode: tested.reason ?? undefined,
      reference,
    })
    return tested
  })
}

type BuyerDelivery = Omit<DeliveryView, "recipient_type"> & {
  /** The number that the person knows. */
  order_reference: string | null
}

/** What was sent to the buyers. The tests and the emails of the team are not here. */
export async function listBuyerDeliveries(
  pool: Pool,
  filters: DeliveryFilters
): Promise<{ items: BuyerDelivery[]; next_cursor: string | null }> {
  const page = await listDeliveries(pool, { ...filters, recipient_type: "consumer" })
  const found = await pool.query<{ id: string; reference: string }>(
    `SELECT id, COALESCE(external_order_id, id) AS reference FROM "order" WHERE id = ANY ($1)`,
    [page.items.map(({ order_id }) => order_id)]
  )
  const references = new Map(found.rows.map(({ id, reference }) => [id, reference]))
  return {
    items: page.items.map(({ recipient_type: _, ...item }) => ({
      ...item,
      order_reference: references.get(item.order_id ?? "") ?? null,
    })),
    next_cursor: page.next_cursor,
  }
}
