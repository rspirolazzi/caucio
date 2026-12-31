import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { withTrackingAccess } from "../../../../lib/tracking-auth"
import { gatewayClientFromEnv } from "../../../../services/notifications/gateway-client"
import { requestTelegramLink } from "../../../../services/notifications/telegram"

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await withTrackingAccess(pool, req, res, async ({ consumerId }) => {
    res.status(201).json(await requestTelegramLink(pool, gatewayClientFromEnv(), consumerId))
    return true
  })
}
