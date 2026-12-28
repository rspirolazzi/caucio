import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../lib/db"
import { authorizeInternal } from "../../../lib/internal-auth"
import { readAccess, setAccess } from "../../../lib/tenant-access"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  res.status(200).json(await readAccess(pool))
}

export async function PUT(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const body = (req.body ?? {}) as Record<string, unknown>
  if (typeof body.suspended !== "boolean" || Object.keys(body).length !== 1) {
    res.status(422).json({ code: "INVALID_ACCESS", message: "Only a boolean `suspended` is accepted" })
    return
  }
  const access = await setAccess(pool, body.suspended)
  console.log(JSON.stringify({ event: "tenant_access_set", suspended: access.suspended }))
  res.status(200).json(access)
}
