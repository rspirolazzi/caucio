import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../../../../lib/db"
import { authorizeInternal } from "../../../../lib/internal-auth"
import { exactBody } from "../../../../lib/notification-routes"
import { wakeDispatcher } from "../../../../services/notifications/dispatcher"
import {
  type IngestionFailure,
  recordIngestionFailure,
} from "../../../../services/notifications/events"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

const CHANNEL = /^[a-z][a-z0-9_-]{0,63}$/
const REASON = /^[A-Z][A-Z0-9_]{0,63}$/
const DATE_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/

/** Only codes are accepted, so that a text with data of a buyer can never be stored. */
function parseFailure(req: MedusaRequest): IngestionFailure | null {
  const body = exactBody(req, ["channel", "reason", "count", "window_start"])
  if (!body) return null
  const { channel, reason, count, window_start: start } = body
  if (typeof channel !== "string" || !CHANNEL.test(channel)) return null
  if (typeof reason !== "string" || !REASON.test(reason)) return null
  if (!Number.isInteger(count) || (count as number) < 1 || (count as number) > 2 ** 31 - 1) {
    return null
  }
  if (typeof start !== "string" || !DATE_TIME.test(start)) return null
  const windowStart = new Date(start)
  if (Number.isNaN(windowStart.getTime())) return null
  return { channel, reason, count: count as number, windowStart }
}

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const failure = parseFailure(req)
  if (!failure) {
    res.status(422).json({ code: "VALIDATION_ERROR", message: "The failure is not valid" })
    return
  }
  try {
    await recordIngestionFailure(pool, failure)
  } catch (error) {
    const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
    console.error(JSON.stringify({ event: "ingestion_failure_not_recorded", error: name, code }))
    res.status(500).json({
      code: "INGESTION_FAILURE_NOT_RECORDED",
      message: "The failure could not be recorded",
    })
    return
  }
  void wakeDispatcher(pool)
  res.status(202).send()
}
