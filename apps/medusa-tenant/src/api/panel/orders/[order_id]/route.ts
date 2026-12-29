import { panelRoute } from "../../../../lib/panel-routes"
import { loadOrder } from "../../../../services/panel/orders"

export const GET = panelRoute("read", async ({ pool, req, res, session }) => {
  res.json(await loadOrder(pool, String(req.params.order_id), session.user.role))
})
