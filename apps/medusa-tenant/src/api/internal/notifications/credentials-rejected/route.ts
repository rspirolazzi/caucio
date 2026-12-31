import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { pool } from "../../../../lib/pool"
import { authorizeInternal } from "../../../../lib/internal-auth"
import { exactBody } from "../../../../lib/notification-routes"
import { wakeDispatcher } from "../../../../services/notifications/dispatcher"
import { recordCredentialsRejected } from "../../../../services/notifications/events"

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const channel = exactBody(req, ["channel"])?.channel
  if (typeof channel !== "string" || !/^[a-z][a-z0-9_-]{0,63}$/.test(channel)) {
    res.status(422).json({ code: "VALIDATION_ERROR", message: "The channel is not valid" })
    return
  }
  try {
    await recordCredentialsRejected(pool, channel)
  } catch (error) {
    const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
    console.error(JSON.stringify({ event: "credentials_rejection_not_recorded", error: name, code }))
    res.status(500).json({ code: "INTERNAL_ERROR", message: "The notice could not be recorded" })
    return
  }
  void wakeDispatcher(pool)
  res.status(202).send()
}
