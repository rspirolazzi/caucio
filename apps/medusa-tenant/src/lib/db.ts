/**
 * Build one PostgreSQL connection URL for both Medusa and the internal API
 * routes. The control plane normally injects the parts (including the password
 * through Docker secrets), while local development can use DATABASE_URL.
 */
export function buildDatabaseUrl(): string | undefined {
  if (process.env.DATABASE_URL) {
    return process.env.DATABASE_URL
  }
  const host = process.env.DATABASE_HOST
  const name = process.env.DATABASE_NAME
  const user = process.env.DATABASE_USER
  if (!host || !name || !user) {
    return undefined
  }
  const password = process.env.DATABASE_PASSWORD ?? ""
  const port = process.env.DATABASE_PORT ?? "5432"
  return `postgresql://${encodeURIComponent(user)}:${encodeURIComponent(password)}@${host}:${port}/${name}`
}
