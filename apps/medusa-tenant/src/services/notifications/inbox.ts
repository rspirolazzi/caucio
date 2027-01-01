import type { Pool } from "pg"
import {
  NotificationChannelError,
  fromGateway,
  loadEnabledChannels,
  requireGateway,
} from "./channels"
import type { InboxSession, NotificationGatewayClient } from "./gateway-client"

/** The access of the page to the inbox of its order. It expires, and the page asks again. */
export async function openInboxSession(
  pool: Pool,
  gateway: NotificationGatewayClient | null,
  orderId: string
): Promise<InboxSession> {
  if (!(await loadEnabledChannels(pool)).has("in_app")) {
    throw new NotificationChannelError(409, "CHANNEL_NOT_CONFIGURED", "The inbox is not available")
  }
  try {
    return await requireGateway(gateway).createInboxSession(orderId)
  } catch (error) {
    throw fromGateway(error)
  }
}
