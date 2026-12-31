import { invalidRequest, panelRoute } from "../../../../../lib/panel-routes"
import { wakeChannelActions } from "../../../../../services/channel-actions/dispatcher"
import type { Decision } from "../../../../../services/channel-actions/rules"
import { requestAction } from "../../../../../services/channel-actions/store"
import { loadOrder } from "../../../../../services/panel/orders"

const UUID = /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/i
const KINDS: unknown[] = ["accept", "reject", "cancel"]
const FIELDS = ["kind", "idempotency_key", "minutes", "reason", "item_ids"]

const isText = (value: unknown): value is string =>
  typeof value === "string" && value.length > 0 && value.length <= 64

/** The channel has not been told yet when this answers. */
export const POST = panelRoute("write", async ({ pool, req, res, session }) => {
  const body = req.body as Record<string, unknown> | undefined
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    throw invalidRequest("A body is required")
  }
  if (!Object.keys(body).every((name) => FIELDS.includes(name))) {
    throw invalidRequest(`Only these fields are accepted: ${FIELDS.join(", ")}`)
  }
  const { kind, idempotency_key: key, minutes = null, reason = null, item_ids: items = [] } = body
  if (!KINDS.includes(kind)) throw invalidRequest("kind has to be accept, reject or cancel")
  if (typeof key !== "string" || !UUID.test(key)) {
    throw invalidRequest("idempotency_key has to be a UUID")
  }
  if (minutes !== null && !Number.isInteger(minutes)) {
    throw invalidRequest("minutes has to be a whole number")
  }
  if (reason !== null && !isText(reason)) throw invalidRequest("reason has to be a code")
  if (!Array.isArray(items) || items.length > 100 || !items.every(isText)) {
    throw invalidRequest("item_ids has to be a list of ids")
  }
  const orderId = String(req.params.order_id)
  await requestAction(pool, orderId, session.user.id, {
    kind: kind as Decision,
    key: key.toLowerCase(),
    minutes: minutes as number | null,
    reason: reason as string | null,
    itemIds: [...new Set(items as string[])],
  })
  wakeChannelActions(pool)
  res.status(202).json(await loadOrder(pool, orderId, session.user.role))
})
