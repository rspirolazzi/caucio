import type { MedusaNextFunction, MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import type { Pool } from "pg"
import { panelHeaders } from "./panel-routes"
import { readSession, sentToken } from "./panel-session"

export interface TenantAccess {
  suspended: boolean
  updated_at: Date
}

const COLUMNS = `"suspended", "updated_at"`

function single(rows: TenantAccess[]): TenantAccess {
  if (!rows[0]) throw new Error("The access state is missing")
  return rows[0]
}

export async function readAccess(pool: Pool): Promise<TenantAccess> {
  return single((await pool.query<TenantAccess>(`SELECT ${COLUMNS} FROM "tenant_access"`)).rows)
}

export async function setAccess(pool: Pool, suspended: boolean): Promise<TenantAccess> {
  const result = await pool.query<TenantAccess>(
    `UPDATE "tenant_access"
        SET "suspended" = $1,
            "updated_at" = CASE WHEN "suspended" = $1 THEN "updated_at" ELSE now() END
      RETURNING ${COLUMNS}`,
    [suspended]
  )
  return single(result.rows)
}

const SUSPENDED = {
  code: "TENANT_SUSPENDED",
  message: "The account is suspended. Contact the platform operator",
}

function isUnder(path: string, root: string): boolean {
  return path === root || path.startsWith(`${root}/`)
}

/**
 * Global middleware. It reads the state on every request, so a suspension also reaches the
 * sessions that were already open. Whatever is not listed here is blocked.
 */
export function tenantAccessGate(pool: Pool) {
  return async (
    req: MedusaRequest,
    res: MedusaResponse,
    next: MedusaNextFunction
  ): Promise<void> => {
    // Routes do not distinguish case, so neither can the gate.
    const path = req.originalUrl.split("?")[0].toLowerCase().replace(/\/+$/, "")
    if (path === "/health" || path === "/internal/access") return next()
    const isPanel = isUnder(path, "/panel")
    if (isPanel) {
      panelHeaders(res)
      // Traefik cannot tell an encoded slash from a real one. No address of the panel has them.
      if (path.includes("%")) {
        res.status(404).json({ code: "NOT_FOUND", message: "The address does not exist" })
        return
      }
    }
    // A CORS preflight has no data, and without its answer the browser hides the real error.
    if (req.method === "OPTIONS") return next()

    let suspended: boolean
    let hasSession = false
    try {
      suspended = (await readAccess(pool)).suspended
      if (suspended && isPanel) {
        const sent = sentToken(req)
        hasSession = sent !== null && (await readSession(pool, sent.token)) !== null
      }
    } catch (error) {
      const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
      console.error(JSON.stringify({ event: "tenant_access_unreadable", error: name, code }))
      res.status(503).json({ code: "ACCESS_STATE_UNAVAILABLE", message: "Try again later" })
      return
    }
    if (!suspended) return next()

    if (isPanel) {
      // The login answers by itself: only who has the right password learns about the suspension.
      if (path === "/panel/session" && req.method === "POST") return next()
      if (hasSession) res.status(403).json(SUSPENDED)
      else res.status(401).json({ code: "UNAUTHORIZED", message: "There is no valid session" })
      return
    }
    if (isUnder(path, "/public")) {
      // The same answer as a withdrawn route: consumers must not learn about the suspension.
      res.status(404).type("text/plain").send("404 page not found\n")
      return
    }
    if (isUnder(path, "/internal") && req.headers["x-actor-id"] === undefined) {
      // The operator can still read. The route checks the internal token.
      if (req.method === "GET") return next()
      // The name can change meanwhile, and it does not affect the orders.
      if (path === "/internal/merchant-profile") return next()
      // n8n takes a 4xx as a definitive rejection and the order would be lost. After a 503
      // the delivery stays as failed, and it can be sent again.
      res.status(503).json(SUSPENDED)
      return
    }
    res.status(403).json(SUSPENDED)
  }
}
