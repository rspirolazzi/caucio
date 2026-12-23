import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { authorizeInternal } from "../../../../../lib/internal-auth"
import { buildDatabaseUrl } from "../../../../../lib/db"
import {
  OrderStateTransitionError,
  type TransitionRequest,
} from "../../../../../services/order-state-types"
import { transitionOrder } from "../../../../../services/order-state-transitions"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const params = req.params as { id?: string }
  const orderId = params.id
  const body = (req.body ?? {}) as Partial<TransitionRequest>
  if (!orderId || !body.to_status || !body.actor?.id || !body.actor?.type) {
    res.status(422).json({
      code: "ORDER_VALIDATION_FAILED",
      message: "order id, to_status and actor are required",
    })
    return
  }
  if (body.actor.type !== "system" && body.actor.type !== "user") {
    res.status(422).json({ code: "INVALID_ACTOR", message: "Unknown actor type" })
    return
  }
  if (
    body.to_status.length > 64 ||
    body.actor.id.length > 255 ||
    (body.channel?.length ?? 0) > 64 ||
    (body.idempotency_key?.length ?? 0) > 255 ||
    (body.reason?.length ?? 0) > 500
  ) {
    res.status(422).json({
      type: "about:blank",
      title: "ORDER_VALIDATION_FAILED",
      status: 422,
      detail: "One or more transition fields exceed their allowed length",
      code: "ORDER_VALIDATION_FAILED",
    })
    return
  }
  try {
    const response = await transitionOrder(pool, orderId, body.to_status, {
      actor: body.actor,
      channel: body.channel ?? "panel",
      idempotencyKey: body.idempotency_key ?? null,
      reason: body.reason ?? null,
    })
    res.status(200).json(response)
  } catch (error) {
    if (error instanceof OrderStateTransitionError) {
      res.status(error.status).json({ code: error.code, message: error.message })
      return
    }
    res.status(500).json({
      code: "ORDER_STATE_TRANSITION_FAILED",
      message: "The order state could not be transitioned",
    })
  }
}
