import type { Pool } from "pg"
import type { PanelRole } from "./panel-actor"

export interface PanelUser {
  id: string
  email: string
  role: PanelRole
  status: "pending" | "active" | "revoked"
  password_expires_at: Date | null
  created_at: Date
  revoked_at: Date | null
}

/** Also the revoked ones. The password hash never leaves the database. */
export async function listPanelUsers(pool: Pool): Promise<PanelUser[]> {
  const result = await pool.query<PanelUser>(
    `SELECT id, email, role,
            CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
                 WHEN must_change_password THEN 'pending'
                 ELSE 'active' END AS status,
            password_expires_at, created_at, revoked_at
       FROM panel_user
      ORDER BY created_at, id`
  )
  return result.rows
}
