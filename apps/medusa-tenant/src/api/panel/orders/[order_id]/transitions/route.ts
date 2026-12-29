import { invalidRequest, panelRoute, readPanelBody } from "../../../../../lib/panel-routes"
import { changeStatus, loadOrder } from "../../../../../services/panel/orders"

const UUID = /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/i

export const POST = panelRoute("write", async ({ pool, req, res, session }) => {
  const orderId = String(req.params.order_id)
  const body = readPanelBody(req, "from_status", "to_status", "idempotency_key")
  const { from_status: from, to_status: to, idempotency_key: key } = body
  const isState = (value: unknown): value is string =>
    typeof value === "string" && /^\w{1,64}$/.test(value)
  if (!isState(from) || !isState(to) || from === to) {
    throw invalidRequest("from_status and to_status have to be two different states")
  }
  if (typeof key !== "string" || !UUID.test(key)) {
    throw invalidRequest("idempotency_key has to be a UUID")
  }
  await changeStatus(pool, orderId, session.user.id, { from, to, key: key.toLowerCase() })
  res.json(await loadOrder(pool, orderId, session.user.role))
})
