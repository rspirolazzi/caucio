import { recordActivity } from "../../../lib/panel-activity"
import { panelRoute } from "../../../lib/panel-routes"
import { closeUserSessions, sessionCookie } from "../../../lib/panel-session"
import { withTransaction } from "../../../services/order-state-transitions"

export const DELETE = panelRoute("any", async ({ pool, res, session, reference }) => {
  const actorId = session.user.id
  await withTransaction(pool, async (client) => {
    await closeUserSessions(client, actorId)
    await recordActivity(client, {
      actorId, action: "session.all_closed", target: actorId, result: "succeeded", reference,
    })
  })
  res.setHeader("Set-Cookie", sessionCookie(null))
  res.status(204).end()
})
