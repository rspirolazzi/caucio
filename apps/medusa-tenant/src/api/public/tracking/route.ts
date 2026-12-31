import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../lib/pool"
import { withTrackingAccess } from "../../../lib/tracking-auth"
import { gatewayClientFromEnv } from "../../../services/notifications/gateway-client"
import { getTracking } from "../../../services/notifications/tracking"

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await withTrackingAccess(pool, req, res, async (access) => {
    const tracking = await getTracking(pool, gatewayClientFromEnv(), access)
    if (tracking) res.status(200).json(tracking)
    return tracking !== null
  })
}
