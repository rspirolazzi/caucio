import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import type { Pool } from "pg"
import { authorizeInternal } from "./internal-auth"
import { type PanelActor, type PanelRole, authorizePanelActor } from "./panel-actor"
import { NotificationChannelError } from "../services/notifications/channels"

/** Run an operation that only an admin of the tenant can do. */
export function asAdmin(
  pool: Pool,
  req: MedusaRequest,
  res: MedusaResponse,
  operation: (actor: PanelActor) => Promise<void>
): Promise<void> {
  return asPanelUser(pool, req, res, ["admin"], operation)
}

/** Run an operation that only some roles of the tenant can do. */
export async function asPanelUser(
  pool: Pool,
  req: MedusaRequest,
  res: MedusaResponse,
  roles: readonly PanelRole[],
  operation: (actor: PanelActor) => Promise<void>
): Promise<void> {
  if (!authorizeInternal(req, res)) return
  try {
    const actor = await authorizePanelActor(pool, req, res, roles)
    if (actor) await operation(actor)
  } catch (error) {
    if (error instanceof NotificationChannelError) {
      res.status(error.status).json({ code: error.code, message: error.message })
      return
    }
    // The error is not logged as is: it could carry the request, which has credentials.
    const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
    console.error(JSON.stringify({ event: "notification_channel_failed", error: name, code }))
    res.status(500).json({
      code: "NOTIFICATION_CHANNEL_FAILED",
      message: "The notification channel could not be read or updated",
    })
  }
}

/** The body as an object with exactly the given keys, or null. */
export function exactBody(req: MedusaRequest, keys: string[]): Record<string, unknown> | null {
  const body = req.body as unknown
  if (typeof body !== "object" || body === null || Array.isArray(body)) return null
  const found = Object.keys(body)
  if (found.length !== keys.length || !keys.every((key) => found.includes(key))) return null
  return body as Record<string, unknown>
}
