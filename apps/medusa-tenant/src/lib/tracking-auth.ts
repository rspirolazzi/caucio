import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import type { Pool } from "pg"
import { NotificationChannelError } from "../services/notifications/channels"
import { resolveTrackingToken } from "../services/notifications/tracking-links"

export interface TrackingAccess {
  orderId: string
  consumerId: string
}

function unavailable(res: MedusaResponse): void {
  res.status(410).json({ code: "LINK_UNAVAILABLE", message: "The link is not available" })
}

/**
 * Run a public operation for the holder of a link. Every unusable link gets the same
 * answer. The operation returns false when the order is no longer there.
 */
export async function withTrackingAccess(
  pool: Pool,
  req: MedusaRequest,
  res: MedusaResponse,
  operation: (access: TrackingAccess) => Promise<boolean>
): Promise<void> {
  res.setHeader("Cache-Control", "no-store")
  try {
    const secret = process.env.TRACKING_LINK_SECRET
    const access = secret
      ? await resolveTrackingToken(pool, secret, req.headers["x-tracking-token"])
      : null
    if (!access || !(await operation(access))) unavailable(res)
  } catch (error) {
    if (error instanceof NotificationChannelError) {
      res.status(error.status).json({ code: error.code, message: error.message })
      return
    }
    const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
    console.error(JSON.stringify({ event: "tracking_failed", error: name, code }))
    res.status(500).json({ code: "TRACKING_FAILED", message: "The operation could not be completed" })
  }
}
