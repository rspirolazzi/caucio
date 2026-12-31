import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { withTrackingAccess } from "../../../../lib/tracking-auth"
import { savePreferences } from "../../../../services/notifications/preferences"

export async function PUT(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await withTrackingAccess(pool, req, res, async ({ consumerId }) => {
    res.status(200).json(await savePreferences(pool, consumerId, req.body))
    return true
  })
}
