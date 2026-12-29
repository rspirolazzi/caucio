import type { Pool, PoolClient } from "pg"
import { loadMerchantName } from "../../lib/merchant-profile"
import { recordActivity } from "../../lib/panel-activity"
import { invalidRequest, PanelError } from "../../lib/panel-routes"
import {
  closeUserSessions,
  openSession,
  type PanelSession,
  type SessionClient,
} from "../../lib/panel-session"
import {
  hashPassword,
  isAcceptablePassword,
  UNKNOWN_USER_HASH,
  verifyPassword,
} from "../../lib/passwords"
import { readAccess } from "../../lib/tenant-access"
import { withTransaction } from "../order-state-transitions"

const MAX_FAILURES = 5
const LOCK = "interval '15 minutes'"

type Person = PanelSession["user"]
export type Me = Person & { merchant_name: string }

export const invalidCredentials = () =>
  new PanelError(401, "INVALID_CREDENTIALS", "The credentials are not valid")

export async function describeMe(pool: Pool, person: Person): Promise<Me> {
  const { id, email, role, must_change_password } = person
  return { id, email, role, must_change_password, merchant_name: await loadMerchantName(pool) }
}

interface Attempt {
  /** Null if there is no such account, or it cannot be used now. */
  id: string | null
  /** The password that was compared, to notice if it changes meanwhile. */
  hash: string
  valid: boolean
}

/** Always calculates one password, so the time does not tell which accounts exist. */
async function tryPassword(
  pool: Pool,
  account: { column: "email" | "id"; value: string },
  password: string
): Promise<Attempt> {
  const found = await pool.query<{ id: string; password_hash: string; expired: boolean }>(
    `SELECT id, password_hash, COALESCE(password_expires_at <= now(), false) AS expired
       FROM panel_user
      WHERE ${account.column} = $1 AND revoked_at IS NULL
        AND (locked_until IS NULL OR locked_until <= now())`,
    [account.value]
  )
  const user = found.rows[0]
  const hash = user?.password_hash ?? UNKNOWN_USER_HASH
  const matches = await verifyPassword(password, hash)
  return { id: user?.id ?? null, hash, valid: matches && user?.expired === false }
}

/** False if it was locked, revoked or given another password while this one was calculated. */
async function clearFailures(client: PoolClient, { id, hash }: Attempt): Promise<boolean> {
  const cleared = await client.query(
    `UPDATE panel_user SET failed_attempts = 0, locked_until = NULL
      WHERE id = $1 AND password_hash = $2 AND revoked_at IS NULL
        AND (locked_until IS NULL OR locked_until <= now())`,
    [id, hash]
  )
  return cleared.rowCount === 1
}

/**
 * Only the attempts on an account that can be locked are saved, so nobody can fill the table
 * from outside. The others stay in the log, without the email.
 */
async function noteFailure(
  pool: Pool,
  id: string | null,
  action: "session.rejected" | "password.changed",
  reference: string
): Promise<void> {
  const counted =
    id !== null &&
    (await withTransaction(pool, async (client) => {
      const failed = await client.query<{ locked: boolean }>(
        `UPDATE panel_user
            SET failed_attempts = CASE WHEN failed_attempts + 1 >= $2 THEN 0
                                       ELSE failed_attempts + 1 END,
                locked_until = CASE WHEN failed_attempts + 1 >= $2 THEN now() + ${LOCK} END
          WHERE id = $1 AND revoked_at IS NULL
            AND (locked_until IS NULL OR locked_until <= now())
          RETURNING locked_until IS NOT NULL AS locked`,
        [id, MAX_FAILURES]
      )
      if (!failed.rows[0]) return false
      const entry = { actorId: id, target: id, result: "rejected", reference } as const
      await recordActivity(client, { ...entry, action, errorCode: "INVALID_CREDENTIALS" })
      if (failed.rows[0].locked) {
        await recordActivity(client, { ...entry, action: "account.locked", result: "succeeded" })
      }
      return true
    }))
  if (!counted) console.warn(JSON.stringify({ event: "panel_access_rejected", action, reference }))
}

export async function logIn(
  pool: Pool,
  request: { email: string; password: string; client: SessionClient; reference: string }
): Promise<{ me: Me; token: string }> {
  const { reference } = request
  const email = request.email.trim().toLowerCase()
  const attempt = await tryPassword(pool, { column: "email", value: email }, request.password)
  if (!attempt.valid || !attempt.id) {
    await noteFailure(pool, attempt.id, "session.rejected", reference)
    throw invalidCredentials()
  }
  const id = attempt.id
  // After the password: only who has it learns about the suspension.
  const { suspended } = await readAccess(pool)
  const opened = await withTransaction(pool, async (client) => {
    if (!(await clearFailures(client, attempt))) return null
    const entry = { actorId: id, target: id, reference }
    if (suspended) {
      await recordActivity(client, {
        ...entry,
        action: "session.rejected",
        result: "rejected",
        errorCode: "TENANT_SUSPENDED",
      })
      return "suspended" as const
    }
    await recordActivity(client, { ...entry, action: "session.created", result: "succeeded" })
    const token = await openSession(client, id, request.client)
    const person = await client.query<Person>(
      `SELECT id, email, role, must_change_password FROM panel_user WHERE id = $1`,
      [id]
    )
    return { token, person: person.rows[0] }
  })
  if (!opened) throw invalidCredentials()
  if (opened === "suspended") {
    throw new PanelError(403, "TENANT_SUSPENDED", "The account is suspended")
  }
  return { me: await describeMe(pool, opened.person), token: opened.token }
}

/** Closes the other sessions of the person, in case somebody else had the old password. */
export async function changeOwnPassword(
  pool: Pool,
  session: PanelSession,
  request: { current: string; next: unknown; reference: string }
): Promise<void> {
  const { id, email } = session.user
  const { current, next, reference } = request
  if (!isAcceptablePassword(next) || next === current || next.trim().toLowerCase() === email) {
    throw invalidRequest(
      "The new password needs 12 to 128 characters and cannot be the current one or the email"
    )
  }
  const attempt = await tryPassword(pool, { column: "id", value: id }, current)
  if (!attempt.valid) {
    await noteFailure(pool, attempt.id, "password.changed", reference)
    throw invalidCredentials()
  }
  const hash = await hashPassword(next)
  const changed = await withTransaction(pool, async (client) => {
    if (!(await clearFailures(client, attempt))) return false
    await client.query(
      `UPDATE panel_user
          SET password_hash = $2, must_change_password = false, password_expires_at = NULL,
              updated_at = now()
        WHERE id = $1`,
      [id, hash]
    )
    await closeUserSessions(client, id, session.id)
    await recordActivity(client, {
      actorId: id,
      action: "password.changed",
      target: id,
      result: "succeeded",
      reference,
    })
    return true
  })
  if (!changed) throw invalidCredentials()
}
