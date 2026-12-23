import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Modules } from "@medusajs/framework/utils"
import { Pool } from "pg"
import { authorizeInternal } from "../../../lib/internal-auth"
import { buildDatabaseUrl } from "../../../lib/db"
import {
  type IngestedOrderPayload,
  upsertIngestedOrder,
} from "../../../services/order-ingestion"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

const CANONICAL = new Set([
  "CREATED",
  "IN_PREPARATION",
  "READY",
  "IN_TRANSIT",
  "DELIVERED",
  "CANCELLED",
  "FAILED",
])

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const body = req.body as Partial<IngestedOrderPayload>
  if (
    !body.event_id ||
    !body.channel ||
    !body.external_order_id ||
    !body.raw_status ||
    body.mapping_missing === undefined
  ) {
    res.status(422).json({
      code: "ORDER_VALIDATION_FAILED",
      message: "event_id, channel, external_order_id, raw_status and mapping_missing are required",
    })
    return
  }
  if (body.status && !CANONICAL.has(body.status)) {
    res.status(422).json({
      code: "INVALID_CANONICAL_STATUS",
      message: "The canonical status is not valid",
    })
    return
  }
  try {
    const orderService = req.scope.resolve(Modules.ORDER) as any
    const result = await upsertIngestedOrder(
      orderService,
      pool,
      body as IngestedOrderPayload
    )
    console.log(
      JSON.stringify({
        event: "order_ingested",
        order_id: result.order_id,
        channel: body.channel,
        external_order_id: body.external_order_id,
        event_id: body.event_id,
        mapping_missing: body.mapping_missing,
      })
    )
    res.status(result.created ? 201 : 200).json(result)
  } catch (error) {
    res.status(500).json({
      code: "ORDER_INGESTION_FAILED",
      message: "The order could not be persisted",
    })
  }
}
