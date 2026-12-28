import { Pool } from "pg"
import { buildDatabaseUrl } from "../lib/db"
import { logPending, wakeDispatcher } from "../services/notifications/dispatcher"

const pool = new Pool({ connectionString: buildDatabaseUrl(), max: 2 })

/**
 * Backup of the immediate dispatch: it picks up what was left pending by a restart
 * or by an unavailable gateway.
 */
export default async function dispatchNotifications(): Promise<void> {
  await wakeDispatcher(pool)
  await logPending(pool)
}

export const config = {
  name: "notification-dispatch",
  schedule: "* * * * *",
}
