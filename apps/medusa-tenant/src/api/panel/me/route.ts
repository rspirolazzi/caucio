import { panelRoute } from "../../../lib/panel-routes"
import { describeMe } from "../../../services/panel/access"

export const GET = panelRoute("any", async ({ pool, res, session }) => {
  res.json(await describeMe(pool, session.user))
})
