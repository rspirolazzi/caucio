import type { Pool } from "pg"

export interface MerchantPreference {
  email_enabled: boolean
  sound_enabled: boolean
}

export async function getMerchantPreference(
  pool: Pool,
  userId: string
): Promise<MerchantPreference> {
  const result = await pool.query<MerchantPreference>(
    `SELECT email_enabled, sound_enabled
       FROM panel_user_notification_preference WHERE panel_user_id = $1`,
    [userId]
  )
  return result.rows[0] ?? { email_enabled: false, sound_enabled: false }
}

/** What is missing stays as it was. */
export async function setMerchantPreference(
  pool: Pool,
  userId: string,
  { email_enabled: email, sound_enabled: sound }: Partial<MerchantPreference>
): Promise<MerchantPreference> {
  const result = await pool.query<MerchantPreference>(
    `INSERT INTO panel_user_notification_preference AS saved
       (panel_user_id, email_enabled, sound_enabled)
     VALUES ($1, COALESCE($2, false), COALESCE($3, false))
     ON CONFLICT (panel_user_id) DO UPDATE SET
       email_enabled = COALESCE($2, saved.email_enabled),
       sound_enabled = COALESCE($3, saved.sound_enabled), updated_at = NOW()
     RETURNING email_enabled, sound_enabled`,
    [userId, email ?? null, sound ?? null]
  )
  return result.rows[0]
}
