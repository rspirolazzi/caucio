import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../lib/db"
import { authorizeInternal } from "../../../lib/internal-auth"
import { parseMerchantName, setMerchantName } from "../../../lib/merchant-profile"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function PUT(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const body = (req.body ?? {}) as Record<string, unknown>
  const name = parseMerchantName(body.name)
  if (name === null || Object.keys(body).length !== 1) {
    res.status(422).json({ code: "INVALID_MERCHANT_PROFILE", message: "Only a valid `name` is accepted" })
    return
  }
  await setMerchantName(pool, name)
  res.status(204).end()
}
