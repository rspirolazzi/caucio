import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../../../lib/db"
import { asPanelUser } from "../../../../../../lib/notification-routes"
import { NotificationChannelError } from "../../../../../../services/notifications/channels"
import {
  issueTrackingLink,
  revokeTrackingLink,
  trackingConfigFromEnv,
} from "../../../../../../services/notifications/tracking-links"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asPanelUser(pool, req, res, ["admin", "write"], async () => {
    const config = trackingConfigFromEnv()
    if (!config) {
      throw new NotificationChannelError(
        503,
        "TRACKING_NOT_CONFIGURED",
        "The tracking page is not configured"
      )
    }
    res.status(200).json(await issueTrackingLink(pool, config, req.params.order_id))
  })
}

export async function DELETE(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asPanelUser(pool, req, res, ["admin", "write"], async () => {
    await revokeTrackingLink(pool, req.params.order_id)
    res.status(204).send()
  })
}
