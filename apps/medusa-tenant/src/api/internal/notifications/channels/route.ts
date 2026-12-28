import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../lib/db"
import { asAdmin } from "../../../../lib/notification-routes"
import { listChannels } from "../../../../services/notifications/channels"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asAdmin(pool, req, res, async () => {
    res.status(200).json({ items: await listChannels(pool) })
  })
}
