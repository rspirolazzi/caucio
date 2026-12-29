import type { MedusaRequest } from "@medusajs/framework/http"
import { createHash, randomBytes } from "node:crypto"
import type { Pool, PoolClient } from "pg"
import type { PanelRole } from "./panel-actor"

export const SESSION_COOKIE = "caucio_panel_session"
export type SessionClient = "web" | "android"

export interface PanelSession {
  id: string
  user: { id: string; email: string; role: PanelRole; must_change_password: boolean }
}

const TOKEN = /^[A-Za-z0-9_-]{43}$/
const hash = (token: string) => createHash("sha256").update(token).digest("hex")

/** Returns the token, which is not saved anywhere. */
export async function openSession(
  database: Pool | PoolClient,
  userId: string,
  client: SessionClient
): Promise<string> {
  const token = randomBytes(32).toString("base64url")
  await database.query(
    `INSERT INTO panel_session (panel_user_id, token_hash, client) VALUES ($1, $2, $3)`,
    [userId, hash(token), client]
  )
  return token
}

/** Read on every request, so that a revocation or a new role has effect at once. */
export async function readSession(pool: Pool, token: string): Promise<PanelSession | null> {
  if (!TOKEN.test(token)) return null
  const found = await pool.query<PanelSession["user"] & { session_id: string }>(
    `SELECT session.id AS session_id, person.id, person.email, person.role,
            person.must_change_password
       FROM panel_session session JOIN panel_user person ON person.id = session.panel_user_id
      WHERE session.token_hash = $1 AND session.revoked_at IS NULL
        AND session.expires_at > now() AND session.last_used_at > now() - interval '7 days'
        AND person.revoked_at IS NULL`,
    [hash(token)]
  )
  if (!found.rows[0]) return null
  const { session_id, ...user } = found.rows[0]
  return { id: session_id, user }
}

/** At most one write per minute, although a person makes many requests. */
export async function touchSession(pool: Pool, id: string): Promise<void> {
  await pool.query(
    `UPDATE panel_session SET last_used_at = now()
      WHERE id = $1 AND last_used_at < now() - interval '1 minute'`,
    [id]
  )
}

export async function closeSession(database: Pool | PoolClient, id: string): Promise<void> {
  await database.query(
    `UPDATE panel_session SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL`,
    [id]
  )
}

export async function closeUserSessions(
  database: Pool | PoolClient,
  userId: string,
  exceptId: string | null = null
): Promise<void> {
  await database.query(
    `UPDATE panel_session SET revoked_at = now()
      WHERE panel_user_id = $1 AND revoked_at IS NULL AND id IS DISTINCT FROM $2::uuid`,
    [userId, exceptId]
  )
}

/** The ones that stopped being valid more than 30 days ago. */
export async function deleteOldSessions(pool: Pool): Promise<number> {
  const deleted = await pool.query(
    `DELETE FROM panel_session
      WHERE LEAST(revoked_at, expires_at, last_used_at + interval '7 days')
            < now() - interval '30 days'`
  )
  return deleted.rowCount ?? 0
}

export interface SentToken {
  token: string
  /** A browser adds the cookie by itself, also to what another site asks. */
  fromCookie: boolean
}

export function sentToken(req: MedusaRequest): SentToken | null {
  const { authorization, cookie } = req.headers
  if (authorization !== undefined) {
    const token = /^Bearer (\S+)$/i.exec(authorization)?.[1]
    return token ? { token, fromCookie: false } : null
  }
  for (const pair of (cookie ?? "").split(";")) {
    const [name, value] = pair.trim().split("=", 2)
    if (name === SESSION_COOKIE && value) return { token: value, fromCookie: true }
  }
  return null
}

/** The address of the application, as the browser sends it in `Origin`. */
export function panelOrigin(): string {
  const address = process.env.USER_PANEL_BASE_URL ?? ""
  return URL.canParse(address) ? new URL(address).origin : ""
}

/** Without a token, the cookie that deletes it. */
export function sessionCookie(token: string | null): string {
  const parts = [
    `${SESSION_COOKIE}=${token ?? ""}`,
    `Path=/api/${process.env.TENANT_SLUG}`,
    `Max-Age=${token ? 30 * 24 * 60 * 60 : 0}`,
    "HttpOnly",
    "SameSite=Strict",
  ]
  if (panelOrigin().startsWith("https://")) parts.push("Secure")
  return parts.join("; ")
}
