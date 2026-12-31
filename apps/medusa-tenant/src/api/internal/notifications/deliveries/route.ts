import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { asAdmin } from "../../../../lib/notification-routes"
import { listDeliveries, parseDeliveryFilters } from "../../../../services/notifications/deliveries"

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asAdmin(pool, req, res, async () => {
    const filters = parseDeliveryFilters(req.query as Record<string, unknown>)
    res.status(200).json(await listDeliveries(pool, filters))
  })
}
