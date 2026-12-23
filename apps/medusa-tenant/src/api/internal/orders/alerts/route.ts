import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { authorizeInternal } from "../../../../lib/internal-auth"
import { buildDatabaseUrl } from "../../../../lib/db"
import { listMappingAlerts } from "../../../../services/order-ingestion"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const query = req.query as {
    channel?: string
    resolved?: string
    limit?: string
    cursor?: string
  }
  const resolved =
    query.resolved === "true" ? true : query.resolved === "false" ? false : undefined
  try {
    const items = await listMappingAlerts(pool, {
      channel: query.channel,
      resolved,
      limit: query.limit ? Number(query.limit) : 50,
    })
    console.log(
      JSON.stringify({
        event: "order_alerts_read",
        channel: query.channel ?? null,
        count: items.length,
      })
    )
    res.status(200).json({ items, next_cursor: null })
  } catch (error) {
    res.status(500).json({
      code: "ORDER_ALERTS_FAILED",
      message: "The mapping alerts could not be read",
    })
  }
}
