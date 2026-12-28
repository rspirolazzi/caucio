import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../lib/db"
import { withTrackingAccess } from "../../../../lib/tracking-auth"
import { savePreferences } from "../../../../services/notifications/preferences"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function PUT(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await withTrackingAccess(pool, req, res, async ({ consumerId }) => {
    res.status(200).json(await savePreferences(pool, consumerId, req.body))
    return true
  })
}
