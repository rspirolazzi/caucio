import { Pool } from "pg"
import { buildDatabaseUrl } from "./db"

/**
 * The only pool of our routes and jobs. One in each file could open more connections than
 * PostgreSQL has, and with many orders at once everything failed, also for the other tenants.
 * Whoever holds a connection must not ask for another one: with all of them taken, nobody ends.
 */
export const pool = new Pool({
  connectionString: buildDatabaseUrl(),
  max: 10,
  // Without a limit, requests would wait forever while the database is down.
  connectionTimeoutMillis: 5000,
})

// Without this, losing a connection that nobody uses would stop the process.
pool.on("error", (error: Error & { code?: string }) =>
  console.error(JSON.stringify({ event: "database_connection_lost", code: error.code ?? error.name }))
)
