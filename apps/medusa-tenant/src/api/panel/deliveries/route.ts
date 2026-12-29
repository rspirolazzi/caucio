import { readList } from "../../../lib/panel-query"
import { invalidRequest, panelRoute } from "../../../lib/panel-routes"
import { DELIVERY_STATUSES, parseDeliveryFilters } from "../../../services/notifications/deliveries"
import { listBuyerDeliveries } from "../../../services/panel/channels"

export const GET = panelRoute("admin", async ({ pool, req, res }) => {
  const { order_id, limit, cursor, ...others } = req.query as Record<string, unknown>
  const statuses = readList(others, "status")
  if (!statuses.every((status) => DELIVERY_STATUSES.has(status))) {
    throw invalidRequest("status is not valid")
  }
  if (typeof order_id === "string" && (order_id.length > 255 || order_id.includes("\0"))) {
    throw invalidRequest("order_id is not valid")
  }
  const filters = parseDeliveryFilters({ order_id, limit, cursor })
  res.json(await listBuyerDeliveries(pool, { ...filters, statuses }))
})
