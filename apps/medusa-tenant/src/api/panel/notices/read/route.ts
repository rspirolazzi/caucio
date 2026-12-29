import { UUID } from "../../../../lib/panel-actor"
import { invalidRequest, panelRoute, readPanelBody } from "../../../../lib/panel-routes"
import { countUnread, markRead, type ReadNotices } from "../../../../services/panel/notices"

const isId = (value: unknown): value is string => typeof value === "string" && UUID.test(value)

function readWhich(body: Record<string, unknown>): ReadNotices {
  const { ids, up_to: upTo } = body
  if (isId(upTo)) return { upTo }
  if (Array.isArray(ids) && ids.length >= 1 && ids.length <= 100 && ids.every(isId)) return { ids }
  throw invalidRequest("The notices are not valid")
}

export const POST = panelRoute("write", async ({ pool, req, res, session }) => {
  const several = typeof req.body === "object" && req.body !== null && "ids" in req.body
  const which = readWhich(readPanelBody(req, several ? "ids" : "up_to"))
  await markRead(pool, session.user.id, which)
  res.json({ unread: await countUnread(pool, session.user.id) })
})
