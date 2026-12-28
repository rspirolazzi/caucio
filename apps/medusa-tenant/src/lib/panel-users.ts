import type { Pool } from "pg"
import { withTransaction } from "../services/order-state-transitions"
import type { PanelRole } from "./panel-actor"
import { hashPassword, UNKNOWN_USER_HASH, verifyPassword } from "./passwords"

export const MAX_PANEL_USERS = 3
const TEMPORARY_PASSWORD_EXPIRY = "now() + interval '7 days'"

export interface PanelUser {
  id: string
  email: string
  role: PanelRole
  status: "pending" | "active" | "revoked"
  password_expires_at: Date | null
  created_at: Date
  revoked_at: Date | null
}

export class PanelUserError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = "PanelUserError"
    this.status = status
    this.code = code
  }
}

const notFound = () => new PanelUserError(404, "PANEL_USER_NOT_FOUND", "The user does not exist")

/** The password hash never leaves the database. */
const COLUMNS = `id, email, role,
            CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
                 WHEN must_change_password THEN 'pending'
                 ELSE 'active' END AS status,
            password_expires_at, created_at, revoked_at`

/** Also the revoked ones. */
export async function listPanelUsers(pool: Pool): Promise<PanelUser[]> {
  const result = await pool.query<PanelUser>(
    `SELECT ${COLUMNS} FROM panel_user ORDER BY created_at, id`
  )
  return result.rows
}

/** A revoked user with the same email is recovered, so its previous actions keep their author. */
export async function createPanelUser(
  pool: Pool,
  user: { email: string; role: PanelRole; password: string }
): Promise<PanelUser> {
  const hash = await hashPassword(user.password)
  return withTransaction(pool, async (client) => {
    // One at a time, or two could take the last place. It does not block who reads.
    await client.query(`LOCK TABLE panel_user IN SHARE ROW EXCLUSIVE MODE`)
    const current = await client.query<{ email: string }>(
      `SELECT email FROM panel_user WHERE revoked_at IS NULL`
    )
    if (current.rows.some(({ email }) => email === user.email)) {
      throw new PanelUserError(409, "USER_ALREADY_EXISTS", "There is a user with this email")
    }
    if (current.rows.length >= MAX_PANEL_USERS) {
      throw new PanelUserError(409, "MAX_USERS_REACHED", "The tenant has no room for more users")
    }
    const saved = await client.query<PanelUser>(
      `INSERT INTO panel_user (email, role, password_hash, must_change_password, password_expires_at)
       VALUES ($1, $2, $3, true, ${TEMPORARY_PASSWORD_EXPIRY})
       ON CONFLICT (email) DO UPDATE SET
         role = EXCLUDED.role, password_hash = EXCLUDED.password_hash, must_change_password = true,
         password_expires_at = EXCLUDED.password_expires_at, revoked_at = NULL, updated_at = now()
       RETURNING ${COLUMNS}`,
      [user.email, user.role, hash]
    )
    return saved.rows[0]
  })
}

/** Repeating a change that was already made is not a conflict. */
export async function changeRole(
  pool: Pool,
  id: string,
  role: PanelRole,
  expected: PanelRole
): Promise<PanelUser> {
  const changed = await pool.query<PanelUser>(
    `UPDATE panel_user SET role = $2, updated_at = now()
      WHERE id = $1 AND revoked_at IS NULL AND role IN ($2, $3)
      RETURNING ${COLUMNS}`,
    [id, role, expected]
  )
  if (changed.rows[0]) return changed.rows[0]
  const found = await pool.query(`SELECT 1 FROM panel_user WHERE id = $1 AND revoked_at IS NULL`, [id])
  if (!found.rows[0]) throw notFound()
  throw new PanelUserError(409, "STALE_DATA", "The role changed meanwhile")
}

/** Every request reads the user again, so it has effect at once. Repeating it changes nothing. */
export async function revokePanelUser(pool: Pool, id: string): Promise<void> {
  const revoked = await pool.query(
    `UPDATE panel_user
        SET updated_at = CASE WHEN revoked_at IS NULL THEN now() ELSE updated_at END,
            revoked_at = COALESCE(revoked_at, now())
      WHERE id = $1`,
    [id]
  )
  if (!revoked.rowCount) throw notFound()
}

export async function setTemporaryPassword(
  pool: Pool,
  id: string,
  password: string
): Promise<PanelUser> {
  const hash = await hashPassword(password)
  const changed = await pool.query<PanelUser>(
    `UPDATE panel_user
        SET password_hash = $2, must_change_password = true,
            password_expires_at = ${TEMPORARY_PASSWORD_EXPIRY}, updated_at = now()
      WHERE id = $1 AND revoked_at IS NULL
      RETURNING ${COLUMNS}`,
    [id, hash]
  )
  if (!changed.rows[0]) throw notFound()
  return changed.rows[0]
}

/** Every rejection is the same and takes the same time, so it does not tell which users exist. */
export async function changePassword(
  pool: Pool,
  request: { email: string; current: string; next: string }
): Promise<void> {
  const rejected = () => new PanelUserError(401, "INVALID_CREDENTIALS", "The credentials are not valid")
  const found = await pool.query<{ id: string; password_hash: string; usable: boolean }>(
    `SELECT id, password_hash,
            revoked_at IS NULL
              AND (password_expires_at IS NULL OR password_expires_at > now()) AS usable
       FROM panel_user WHERE email = $1`,
    [request.email]
  )
  const user = found.rows[0]
  const valid = await verifyPassword(request.current, user?.password_hash ?? UNKNOWN_USER_HASH)
  if (!user?.usable || !valid) throw rejected()
  // The conditions discard it if the user was revoked or got another password meanwhile.
  const changed = await pool.query(
    `UPDATE panel_user
        SET password_hash = $2, must_change_password = false, password_expires_at = NULL,
            updated_at = now()
      WHERE id = $1 AND password_hash = $3 AND revoked_at IS NULL`,
    [user.id, await hashPassword(request.next), user.password_hash]
  )
  if (!changed.rowCount) throw rejected()
}
