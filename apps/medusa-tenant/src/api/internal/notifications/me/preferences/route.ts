import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../../lib/db"
import { asPanelUser, exactBody } from "../../../../../lib/notification-routes"
import {
  getMerchantPreference,
  setMerchantPreference,
} from "../../../../../services/notifications/merchant-preferences"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

/** The person is always the one of X-Actor-Id. Nobody can change the choice of another. */
export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asPanelUser(pool, req, res, ["admin", "write"], async (actor) => {
    res.status(200).json(await getMerchantPreference(pool, actor.id))
  })
}

export async function PUT(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  await asPanelUser(pool, req, res, ["admin", "write"], async (actor) => {
    const enabled = exactBody(req, ["email_enabled"])?.email_enabled
    if (typeof enabled !== "boolean") {
      res.status(422).json({ code: "VALIDATION_ERROR", message: "email_enabled must be a boolean" })
      return
    }
    res.status(200).json(await setMerchantPreference(pool, actor.id, enabled))
  })
}
