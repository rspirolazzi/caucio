import { panelRoute } from "../../../lib/panel-routes"
import { listBuyerChannels } from "../../../services/panel/channels"

export const GET = panelRoute("admin", async ({ pool, res }) => {
  res.json({ items: await listBuyerChannels(pool) })
})
