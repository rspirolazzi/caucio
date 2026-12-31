import { pool } from "../lib/pool"
import { deleteOldActivity } from "../lib/panel-activity"
import { deleteOldSessions } from "../lib/panel-session"
import { applyRetention } from "../services/notifications/retention"

export default async function cleanNotifications(): Promise<void> {
  const { events, contacts, orphans } = await applyRetention(pool)
  const sessions = await deleteOldSessions(pool)
  const activity = await deleteOldActivity(pool)
  console.log(
    JSON.stringify({
      event: "notification_retention",
      tenant_id: process.env.TENANT_ID,
      events,
      contacts,
      orphans,
      sessions,
      activity,
    })
  )
}

export const config = {
  name: "notification-retention",
  schedule: "30 6 * * *",
}
