import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../lib/db"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

function authorized(req: MedusaRequest, res: MedusaResponse): boolean {
  const expected = process.env.MEDUSA_INTERNAL_TOKEN
  const provided = req.headers["x-internal-token"]
  if (!expected || provided !== expected) {
    res.status(401).json({ code: "UNAUTHORIZED", message: "Invalid internal token" })
    return false
  }
  return true
}

export async function DELETE(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorized(req, res)) return
  const params = req.params as { email?: string }
  const email = decodeURIComponent(params.email ?? "").toLowerCase()
  if (!email) {
    res.status(422).json({ code: "INVALID_PANEL_USER", message: "Email is required" })
    return
  }
  await pool.query(`DELETE FROM panel_user WHERE email = $1`, [email])
  res.status(204).send()
}
