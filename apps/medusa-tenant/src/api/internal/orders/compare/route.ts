import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { authorizeInternal } from "../../../../lib/internal-auth"
import { compareOrders } from "../../../../services/channel-actions/store"

/** What the channel can list in one day for a store, with room to spare. */
const MAX_ORDERS = 5000

/** What is already here of the orders that the channel tells about, and the ones without news. */
export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const { channel, order_ids: ids } = (req.body ?? {}) as Record<string, unknown>
  if (
    typeof channel !== "string" || !Array.isArray(ids) || ids.length > MAX_ORDERS ||
    !ids.every((id) => typeof id === "string")
  ) {
    res.status(422).json({ code: "VALIDATION_ERROR", message: "channel and order_ids are required" })
    return
  }
  try {
    res.status(200).json(await compareOrders(pool, channel, ids))
  } catch (error) {
    const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
    console.error(JSON.stringify({ event: "orders_not_compared", error: name, code }))
    res.status(500).json({ code: "INTERNAL_ERROR", message: "The orders could not be compared" })
  }
}
