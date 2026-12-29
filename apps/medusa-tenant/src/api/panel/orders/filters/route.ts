import { panelRoute } from "../../../../lib/panel-routes"
import { loadFilters } from "../../../../services/panel/orders"

export const GET = panelRoute("read", async ({ pool, res }) => {
  res.json(await loadFilters(pool))
})
