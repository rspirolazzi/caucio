import { pool } from "../lib/pool"
import { logPending, wakeDispatcher } from "../services/notifications/dispatcher"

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
