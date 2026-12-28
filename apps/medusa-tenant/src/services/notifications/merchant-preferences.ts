import type { Pool } from "pg"

export interface MerchantPreference {
  email_enabled: boolean
}

export async function getMerchantPreference(
  pool: Pool,
  userId: string
): Promise<MerchantPreference> {
  const result = await pool.query<MerchantPreference>(
    `SELECT email_enabled FROM panel_user_notification_preference WHERE panel_user_id = $1`,
    [userId]
  )
  return result.rows[0] ?? { email_enabled: false }
}

export async function setMerchantPreference(
  pool: Pool,
  userId: string,
  emailEnabled: boolean
): Promise<MerchantPreference> {
  await pool.query(
    `INSERT INTO panel_user_notification_preference (panel_user_id, email_enabled)
     VALUES ($1, $2)
     ON CONFLICT (panel_user_id) DO UPDATE SET
       email_enabled = EXCLUDED.email_enabled, updated_at = NOW()`,
    [userId, emailEnabled]
  )
  return { email_enabled: emailEnabled }
}
