import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import type { Pool } from "pg"

export const PANEL_ROLES = ["admin", "write", "read"] as const
export type PanelRole = (typeof PANEL_ROLES)[number]

export interface PanelActor {
  id: string
  role: PanelRole
}

export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * Resolve X-Actor-Id against panel_user on every request, so that a revoked user
 * or a changed role takes effect at once. Without permission, or with a temporary
 * password, it answers 403 and returns null. Call it after authorizeInternal.
 */
export async function authorizePanelActor(
  pool: Pool,
  req: MedusaRequest,
  res: MedusaResponse,
  roles: readonly PanelRole[]
): Promise<PanelActor | null> {
  const id = req.headers["x-actor-id"]
  if (typeof id === "string" && UUID.test(id)) {
    const result = await pool.query<PanelActor & { must_change_password: boolean }>(
      `SELECT id, role, must_change_password FROM panel_user WHERE id = $1 AND revoked_at IS NULL`,
      [id]
    )
    const actor = result.rows[0]
    if (actor?.must_change_password) {
      res.status(403).json({
        code: "PASSWORD_CHANGE_REQUIRED",
        message: "The temporary password has to be changed first",
      })
      return null
    }
    if (actor && roles.includes(actor.role)) return { id: actor.id, role: actor.role }
  }
  res.status(403).json({ code: "FORBIDDEN", message: "The role does not allow this operation" })
  return null
}
