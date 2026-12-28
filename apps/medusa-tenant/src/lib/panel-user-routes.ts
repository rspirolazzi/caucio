import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "./db"
import { authorizeInternal } from "./internal-auth"
import { exactBody } from "./notification-routes"
import { PANEL_ROLES, type PanelRole, UUID } from "./panel-actor"
import { PanelUserError } from "./panel-users"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

type Handler = (context: { pool: Pool; req: MedusaRequest; res: MedusaResponse }) => Promise<void>

/** What the routes of the panel users share: the internal token and the answer to an error. */
export function panelUserRoute(handler: Handler) {
  return async (req: MedusaRequest, res: MedusaResponse): Promise<void> => {
    if (!authorizeInternal(req, res)) return
    try {
      await handler({ pool, req, res })
    } catch (error) {
      if (!(error instanceof PanelUserError)) throw error
      res.status(error.status).json({ code: error.code, message: error.message })
    }
  }
}

export const invalid = (message: string) => new PanelUserError(422, "INVALID_PANEL_USER", message)

/** The body, if it has these fields and no other. */
export function readBody(req: MedusaRequest, ...fields: string[]): Record<string, unknown> {
  const body = exactBody(req, fields)
  if (!body) throw invalid(`Exactly these fields are accepted: ${fields.join(", ")}`)
  return body
}

export function readRole(value: unknown): PanelRole {
  const role = PANEL_ROLES.find((item) => item === value)
  if (!role) throw invalid("The role is not valid")
  return role
}

export function readEmail(value: unknown): string {
  const email = typeof value === "string" ? value.trim().toLowerCase() : ""
  if (email.length > 255 || !/^[^\s@\0]+@[^\s@\0]+$/.test(email)) throw invalid("The email is not valid")
  return email
}

export function readId(req: MedusaRequest): string {
  const { id } = req.params
  // It cannot belong to anybody, and the database would fail to compare it.
  if (!UUID.test(id ?? "")) {
    throw new PanelUserError(404, "PANEL_USER_NOT_FOUND", "The user does not exist")
  }
  return id
}

export function logPanelUser(event: string, id: string): void {
  console.log(JSON.stringify({ event, panel_user_id: id }))
}
