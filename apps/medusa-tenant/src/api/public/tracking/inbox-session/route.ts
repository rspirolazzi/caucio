import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { withTrackingAccess } from "../../../../lib/tracking-auth"
import { gatewayClientFromEnv } from "../../../../services/notifications/gateway-client"
import { openInboxSession } from "../../../../services/notifications/inbox"

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await withTrackingAccess(pool, req, res, async ({ orderId }) => {
    res.status(201).json(await openInboxSession(pool, gatewayClientFromEnv(), orderId))
    return true
  })
}
