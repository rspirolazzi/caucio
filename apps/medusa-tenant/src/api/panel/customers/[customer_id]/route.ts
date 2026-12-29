import { panelRoute } from "../../../../lib/panel-routes"
import { loadCustomer } from "../../../../services/panel/customers"

export const GET = panelRoute("read", async ({ pool, req, res }) => {
  res.json(await loadCustomer(pool, String(req.params.customer_id)))
})
