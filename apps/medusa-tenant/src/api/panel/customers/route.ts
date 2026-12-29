import { readLimit, readSearch } from "../../../lib/panel-query"
import { panelRoute, readCursor } from "../../../lib/panel-routes"
import { listCustomers } from "../../../services/panel/customers"

export const GET = panelRoute("read", async ({ pool, req, res }) => {
  const query = req.query as Record<string, unknown>
  res.json(
    await listCustomers(pool, {
      search: readSearch(req),
      limit: readLimit(query, 100),
      cursor: readCursor(query.cursor),
    })
  )
})
