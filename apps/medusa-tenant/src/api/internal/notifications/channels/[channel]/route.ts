import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../../lib/db"
import { asAdmin, exactBody } from "../../../../../lib/notification-routes"
import { parseChannel, setChannelEnabled } from "../../../../../services/notifications/channels"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function PATCH(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asAdmin(pool, req, res, async (actor) => {
    const channel = parseChannel(req.params.channel)
    const enabled = exactBody(req, ["is_enabled"])?.is_enabled
    if (typeof enabled !== "boolean") {
      res.status(422).json({ code: "VALIDATION_ERROR", message: "is_enabled must be a boolean" })
      return
    }
    res.status(200).json(await setChannelEnabled(pool, channel, enabled, actor.id))
  })
}
