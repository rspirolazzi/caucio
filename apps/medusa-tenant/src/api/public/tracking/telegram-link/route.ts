import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../lib/db"
import { withTrackingAccess } from "../../../../lib/tracking-auth"
import { gatewayClientFromEnv } from "../../../../services/notifications/gateway-client"
import { requestTelegramLink } from "../../../../services/notifications/telegram"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await withTrackingAccess(pool, req, res, async ({ consumerId }) => {
    res.status(201).json(await requestTelegramLink(pool, gatewayClientFromEnv(), consumerId))
    return true
  })
}
