import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { authorizeInternal } from "../../../../lib/internal-auth"
import { countOpen } from "../../../../services/channel-actions/store"

/** What would be left without its channel if somebody disconnected it. */
export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const { channel } = req.query
  if (typeof channel !== "string") {
    res.status(422).json({ code: "VALIDATION_ERROR", message: "channel is required" })
    return
  }
  try {
    res.status(200).json({ open: await countOpen(pool, channel) })
  } catch (error) {
    const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
    console.error(JSON.stringify({ event: "open_orders_not_counted", error: name, code }))
    res.status(500).json({ code: "INTERNAL_ERROR", message: "The orders could not be counted" })
  }
}
