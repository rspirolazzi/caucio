import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../../../lib/db"
import { asPanelUser } from "../../../../../../lib/notification-routes"
import {
  issueTrackingLink,
  requireTrackingConfig,
  revokeTrackingLink,
} from "../../../../../../services/notifications/tracking-links"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asPanelUser(pool, req, res, ["admin", "write"], async () => {
    res.status(200).json(await issueTrackingLink(pool, requireTrackingConfig(), req.params.order_id))
  })
}

export async function DELETE(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asPanelUser(pool, req, res, ["admin", "write"], async () => {
    await revokeTrackingLink(pool, req.params.order_id)
    res.status(204).send()
  })
}
