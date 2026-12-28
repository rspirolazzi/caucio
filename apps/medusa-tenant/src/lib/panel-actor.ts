import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import type { Pool } from "pg"

export type PanelRole = "admin" | "write" | "read"

export interface PanelActor {
  id: string
  role: PanelRole
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * Resolve X-Actor-Id against panel_user on every request, so that a revoked user
 * or a changed role takes effect at once. Without permission it answers 403 and
 * returns null. Call it after authorizeInternal.
 */
export async function authorizePanelActor(
  pool: Pool,
  req: MedusaRequest,
  res: MedusaResponse,
  roles: readonly PanelRole[]
): Promise<PanelActor | null> {
  const id = req.headers["x-actor-id"]
  if (typeof id === "string" && UUID.test(id)) {
    const result = await pool.query<PanelActor>(`SELECT id, role FROM panel_user WHERE id = $1`, [id])
    const actor = result.rows[0]
    if (actor && roles.includes(actor.role)) return { id: actor.id, role: actor.role }
  }
  res.status(403).json({ code: "FORBIDDEN", message: "The role does not allow this operation" })
  return null
}
