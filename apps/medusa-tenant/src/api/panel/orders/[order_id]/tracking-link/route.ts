import { panelRoute } from "../../../../../lib/panel-routes"
import {
  issueTrackingLink,
  requireTrackingConfig,
  revokeTrackingLink,
} from "../../../../../services/notifications/tracking-links"
import { requireOrder } from "../../../../../services/panel/orders"

export const POST = panelRoute("write", async ({ pool, req, res }) => {
  const id = String(req.params.order_id)
  await requireOrder(pool, id)
  res.json(await issueTrackingLink(pool, requireTrackingConfig(), id))
})

export const DELETE = panelRoute("write", async ({ pool, req, res }) => {
  const id = String(req.params.order_id)
  await requireOrder(pool, id)
  await revokeTrackingLink(pool, id)
  res.status(204).end()
})
