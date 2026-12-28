import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../../../lib/db"
import { asAdmin, exactBody } from "../../../../../../lib/notification-routes"
import { testChannel } from "../../../../../../services/notifications/channel-test"
import { parseChannel } from "../../../../../../services/notifications/channels"
import { gatewayClientFromEnv } from "../../../../../../services/notifications/gateway-client"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asAdmin(pool, req, res, async (actor) => {
    const channel = parseChannel(req.params.channel)
    const destination = exactBody(req, ["destination"])?.destination
    if (typeof destination !== "string" || destination.length > 255) {
      res.status(422).json({ code: "VALIDATION_ERROR", message: "destination is required" })
      return
    }
    const result = await testChannel(pool, gatewayClientFromEnv(), {
      channel,
      destination,
      actorId: actor.id,
    })
    res.status(202).json(result)
  })
}
