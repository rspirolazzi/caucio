import { pool } from "../lib/pool"
import { wakeChannelActions } from "../services/channel-actions/dispatcher"

/** Backup of the immediate dispatch: it picks up what was left by a restart. */
export default async function dispatchChannelActions(): Promise<void> {
  wakeChannelActions(pool)
}

export const config = {
  name: "channel-action-dispatch",
  schedule: "* * * * *",
}
