import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { authorizeInternal } from "../../../../../lib/internal-auth"
import { buildDatabaseUrl } from "../../../../../lib/db"
import { OrderStateTransitionError } from "../../../../../services/order-state-types"
import { listStatusHistory } from "../../../../../services/order-state-transitions"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const params = req.params as { id?: string }
  const orderId = params.id
  if (!orderId) {
    res.status(404).json({ code: "STATE_NOT_FOUND", message: "Order not found" })
    return
  }
  const query = req.query as { limit?: string; cursor?: string }
  const limit = query.limit ? Number(query.limit) : 50
  if (!Number.isInteger(limit) || limit < 1 || limit > 200) {
    res.status(422).json({
      code: "ORDER_VALIDATION_FAILED",
      message: "limit must be between 1 and 200",
    })
    return
  }
  try {
    const history = await listStatusHistory(pool, orderId, {
      limit,
      cursor: query.cursor,
    })
    console.log(
      JSON.stringify({
        event: "order_status_history_read",
        order_id: orderId,
        count: history.items.length,
      })
    )
    res.status(200).json(history)
  } catch (error) {
    if (error instanceof OrderStateTransitionError) {
      res.status(error.status).json({ code: error.code, message: error.message })
      return
    }
    res.status(500).json({
      code: "ORDER_STATE_HISTORY_FAILED",
      message: "The order status history could not be read",
    })
  }
}
