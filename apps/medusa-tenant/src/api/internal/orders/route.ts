import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Modules } from "@medusajs/framework/utils"
import { authorizeInternal } from "../../../lib/internal-auth"
import { pool } from "../../../lib/pool"
import { OrderStateTransitionError } from "../../../services/order-state-types"
import {
  type IngestedOrderPayload,
  upsertIngestedOrder,
} from "../../../services/order-ingestion"

const CANONICAL = new Set([
  "CREATED",
  "IN_PREPARATION",
  "READY",
  "IN_TRANSIT",
  "DELIVERED",
  "CANCELLED",
  "FAILED",
])

const isMissing = (value: unknown) => value === undefined || value === null

/** What only the real channels send. */
function validChannelData(body: Partial<IngestedOrderPayload>): boolean {
  const { channel_contract: contract, respond_by: respondBy, fulfilment, partial } = body
  return (
    (isMissing(contract) || (typeof contract === "string" && /^[\w-]{1,32}$/.test(contract))) &&
    (isMissing(respondBy) || (typeof respondBy === "string" && !Number.isNaN(Date.parse(respondBy)))) &&
    (isMissing(fulfilment) || (typeof fulfilment === "object" && !Array.isArray(fulfilment))) &&
    (partial === undefined || typeof partial === "boolean")
  )
}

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
  if (body.mapping_version && body.mapping_version.length > 64) {
    res.status(422).json({
      code: "ORDER_VALIDATION_FAILED",
      message: "mapping_version must be at most 64 characters",
    })
    return
  }
  if (body.raw_status.length > 128) {
    res.status(422).json({
      code: "ORDER_VALIDATION_FAILED",
      message: "raw_status must be at most 128 characters",
    })
    return
  }
  if (!validChannelData(body)) {
    res.status(422).json({
      code: "ORDER_VALIDATION_FAILED",
      message: "channel_contract, respond_by, fulfilment or partial is not valid",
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
        event: result.order_id ? "order_ingested" : "order_event_waiting",
        order_id: result.order_id,
        channel: body.channel,
        external_order_id: body.external_order_id,
        event_id: body.event_id,
        mapping_missing: body.mapping_missing,
        mapping_version: body.mapping_version ?? null,
        state_catalog_version: result.state_catalog_version,
      })
    )
    res.status(result.order_id === null ? 202 : result.created ? 201 : 200).json(result)
  } catch (error) {
    if (error instanceof OrderStateTransitionError) {
      res.status(error.status).json({
        type: "about:blank",
        title: error.code,
        status: error.status,
        detail: error.message,
        code: error.code,
      })
      return
    }
    res.status(500).json({
      code: "ORDER_INGESTION_FAILED",
      message: "The order could not be persisted",
    })
  }
}
