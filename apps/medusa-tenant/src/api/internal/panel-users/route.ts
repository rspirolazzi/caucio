import { randomBytes, scryptSync } from "node:crypto"
import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../lib/db"
import { authorizeInternal } from "../../../lib/internal-auth"
import { listPanelUsers } from "../../../lib/panel-users"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

function hashPassword(password: string): string {
  const salt = randomBytes(16).toString("hex")
  const hash = scryptSync(password, salt, 64).toString("hex")
  return `${salt}:${hash}`
}

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  res.json({ users: await listPanelUsers(pool) })
}

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const body = req.body as {
    email?: string
    role?: string
    password?: string
    must_change_password?: boolean
  }
  if (!body.email || !body.role || !body.password || !["admin", "write", "read"].includes(body.role)) {
    res.status(422).json({ code: "INVALID_PANEL_USER", message: "Invalid panel user payload" })
    return
  }
  const result = await pool.query(
    `INSERT INTO panel_user (email, role, password_hash, must_change_password)
     VALUES ($1, $2, $3, $4)
     ON CONFLICT (email) DO UPDATE SET
       role = EXCLUDED.role,
       password_hash = EXCLUDED.password_hash,
       must_change_password = EXCLUDED.must_change_password,
       updated_at = now()
     RETURNING id`,
    [
      body.email.toLowerCase(),
      body.role,
      hashPassword(body.password),
      body.must_change_password !== false,
    ],
  )
  res.status(201).json({ id: result.rows[0].id })
}
