import type { Pool } from "pg"

/** Of `merchant_profile.name`, which counts characters and not UTF-16 units. */
const MAX_LENGTH = 255

/** Null if it cannot be used as a name. */
export function parseMerchantName(value: unknown): string | null {
  const name = typeof value === "string" ? value.trim() : ""
  // PostgreSQL cannot store a null character.
  return name && [...name].length <= MAX_LENGTH && !name.includes("\0") ? name : null
}

/** Consumers see it. Until it changes for the first time, it is the one of the provisioning. */
export async function loadMerchantName(pool: Pool): Promise<string> {
  const result = await pool.query<{ name: string | null }>(`SELECT name FROM merchant_profile`)
  return result.rows[0]?.name || process.env.MERCHANT_NAME || process.env.TENANT_SLUG || ""
}

export async function setMerchantName(pool: Pool, name: string): Promise<void> {
  await pool.query(
    `INSERT INTO merchant_profile (id, name) VALUES (true, $1)
     ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, updated_at = now()`,
    [name]
  )
}
