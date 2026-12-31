import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { asAdmin } from "../../../../lib/notification-routes"
import { listChannels } from "../../../../services/notifications/channels"

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asAdmin(pool, req, res, async () => {
    res.status(200).json({ items: await listChannels(pool) })
  })
}
