import { readDate, readLimit, readList, readSearch } from "../../../lib/panel-query"
import { panelRoute, readCursor } from "../../../lib/panel-routes"
import { listOrders } from "../../../services/panel/orders"

export const GET = panelRoute("read", async ({ pool, req, res, session }) => {
  const query = req.query as Record<string, unknown>
  res.json(
    await listOrders(pool, {
      statuses: readList(query, "status"),
      channels: readList(query, "channel"),
      from: readDate(query, "from"),
      to: readDate(query, "to"),
      search: readSearch(req),
      limit: readLimit(query, 200),
      cursor: readCursor(query.cursor),
    }, session.user.role)
  )
})
