import { UUID } from "../../../lib/panel-actor"
import { readLimit } from "../../../lib/panel-query"
import { invalidRequest, panelRoute, readCursor } from "../../../lib/panel-routes"
import { listNotices } from "../../../services/panel/notices"

export const GET = panelRoute("write", async ({ pool, req, res, session }) => {
  const query = req.query as Record<string, unknown>
  const cursor = readCursor(query.cursor)
  if (cursor && !UUID.test(cursor.id)) throw invalidRequest("The cursor is not valid")
  res.json(await listNotices(pool, session.user.id, { limit: readLimit(query, 100), cursor }))
})
