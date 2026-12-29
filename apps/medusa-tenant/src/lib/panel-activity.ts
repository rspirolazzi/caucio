import type { Pool, PoolClient } from "pg"

export type PanelAction =
  | "session.created"
  | "session.rejected"
  | "session.closed"
  | "session.all_closed"
  | "account.locked"
  | "password.changed"
  | "user.created"
  | "user.role_changed"
  | "user.revoked"
  | "user.password_reset"
  | "order_states.changed"
  | "channel.credentials_saved"
  | "channel.credentials_deleted"
  | "channel.enabled"
  | "channel.disabled"
  | "channel.tested"

export interface PanelActivity {
  actorId: string
  action: PanelAction
  /** The id of a user, a channel or a version. Never an email or a secret. */
  target?: string
  result: "succeeded" | "rejected" | "failed"
  errorCode?: string
  /** What the person sees next to an error. */
  reference: string
}

/** With the client of a transaction, the change and its record are saved together. */
export async function recordActivity(
  database: Pool | PoolClient,
  activity: PanelActivity
): Promise<void> {
  await database.query(
    `INSERT INTO panel_activity (actor_id, action, target, result, error_code, correlation_id)
     VALUES ($1, $2, $3, $4, $5, $6)`,
    [
      activity.actorId,
      activity.action,
      activity.target ?? null,
      activity.result,
      activity.errorCode ?? null,
      activity.reference,
    ]
  )
}

/** The table refuses to delete anything more recent. */
export async function deleteOldActivity(pool: Pool): Promise<number> {
  const deleted = await pool.query(
    `DELETE FROM panel_activity WHERE occurred_at < now() - interval '365 days'`
  )
  return deleted.rowCount ?? 0
}
