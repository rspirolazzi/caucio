import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { randomUUID } from "node:crypto"
import { Pool } from "pg"
import { NotificationChannelError } from "../services/notifications/channels"
import { OrderStateCatalogError, OrderStateTransitionError } from "../services/order-state-types"
import { buildDatabaseUrl } from "./db"
import { exactBody } from "./notification-routes"
import { PANEL_ROLES, type PanelRole } from "./panel-actor"
import { type PanelSession, panelOrigin, readSession, sentToken, touchSession } from "./panel-session"
import { PanelUserError } from "./panel-users"

const pool = new Pool({ connectionString: buildDatabaseUrl(), connectionTimeoutMillis: 5000 })

export class PanelError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = "PanelError"
    this.status = status
    this.code = code
  }
}

export const invalidRequest = (message: string) => new PanelError(422, "INVALID_REQUEST", message)
export const unauthorized = () => new PanelError(401, "UNAUTHORIZED", "There is no valid session")

const REFERENCE = "X-Correlation-ID"

/** Every answer of /panel has these headers. Returns the reference that the person sees. */
export function panelHeaders(res: MedusaResponse): string {
  const current = res.getHeader(REFERENCE)
  if (typeof current === "string") return current
  const reference = randomUUID()
  res.setHeader("Cache-Control", "no-store")
  res.setHeader(REFERENCE, reference)
  return reference
}

export interface PanelContext {
  pool: Pool
  req: MedusaRequest
  res: MedusaResponse
  reference: string
}

type Handler<C> = (context: C) => Promise<void>

/** Errors with a known code. Any other could carry data, so only its name is logged. */
function isExpected(error: unknown): error is Error & { status: number; code: string } {
  return [
    PanelError,
    PanelUserError,
    NotificationChannelError,
    OrderStateCatalogError,
    OrderStateTransitionError,
  ].some((type) => error instanceof type)
}

/** For the login, which is the only operation without a session. */
export function publicPanelRoute(handler: Handler<PanelContext>) {
  return async (req: MedusaRequest, res: MedusaResponse): Promise<void> => {
    const reference = panelHeaders(res)
    try {
      await handler({ pool, req, res, reference })
    } catch (error) {
      if (isExpected(error)) {
        res.status(error.status).json({ code: error.code, message: error.message })
        return
      }
      const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
      console.error(JSON.stringify({ event: "panel_request_failed", reference, error: name, code }))
      res.status(500).json({ code: "INTERNAL_ERROR", message: "The operation failed" })
    }
  }
}

/** Another site can make a browser send the cookie, but not with this origin. */
export function checkOrigin(req: MedusaRequest): void {
  const expected = panelOrigin()
  if (!expected || req.headers.origin !== expected) {
    throw new PanelError(403, "INVALID_ORIGIN", "The request does not come from the application")
  }
}

function allows(minimum: PanelRole, role: PanelRole): boolean {
  // From more to less.
  return PANEL_ROLES.indexOf(role) <= PANEL_ROLES.indexOf(minimum)
}

/** "any" also admits a temporary password. The suspension was already checked by the gate. */
export function panelRoute(
  minimum: PanelRole | "any",
  handler: Handler<PanelContext & { session: PanelSession }>
) {
  return publicPanelRoute(async (context) => {
    const { req } = context
    const sent = sentToken(req)
    const session = sent && (await readSession(pool, sent.token))
    if (!session) throw unauthorized()
    if (sent.fromCookie && req.method !== "GET" && req.method !== "HEAD") checkOrigin(req)
    if (req.headers["x-background-request"] !== "1") await touchSession(pool, session.id)
    if (minimum !== "any") {
      if (session.user.must_change_password) {
        throw new PanelError(
          403,
          "PASSWORD_CHANGE_REQUIRED",
          "The temporary password has to be changed first"
        )
      }
      if (!allows(minimum, session.user.role)) {
        throw new PanelError(403, "FORBIDDEN", "The role does not allow this operation")
      }
    }
    await handler({ ...context, session })
  })
}

/** The body, if it has these fields and no other. */
export function readPanelBody(req: MedusaRequest, ...fields: string[]): Record<string, unknown> {
  const body = exactBody(req, fields)
  if (!body) throw invalidRequest(`Exactly these fields are accepted: ${fields.join(", ")}`)
  return body
}

/** The position after the last row of a page. */
export interface Cursor {
  /** In UTC and with microseconds: a `Date` would lose them and repeat or skip rows. */
  at: string
  id: string
}

/** How a query returns the `at` of a cursor. */
export const cursorTime = (column: string) =>
  `to_char(${column} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')`

export function writeCursor({ at, id }: Cursor): string {
  return Buffer.from(JSON.stringify([at, id])).toString("base64url")
}

export function readCursor(value: unknown): Cursor | null {
  if (value === undefined) return null
  const rejected = invalidRequest("The cursor is not valid")
  if (typeof value !== "string" || value.length > 600) throw rejected
  let parts: unknown
  try {
    parts = JSON.parse(Buffer.from(value, "base64url").toString("utf8"))
  } catch {
    throw rejected
  }
  if (!Array.isArray(parts) || parts.length !== 2) throw rejected
  const [at, id] = parts as unknown[]
  if (typeof at !== "string" || !/^\d{4}(-\d\d){2}T\d\d(:\d\d){2}\.\d{6}Z$/.test(at)) throw rejected
  // The database would fail with a day that does not exist.
  const date = new Date(at)
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 19) !== at.slice(0, 19)) {
    throw rejected
  }
  if (typeof id !== "string" || !/^[\w:.-]{1,255}$/.test(id)) throw rejected
  return { at, id }
}
