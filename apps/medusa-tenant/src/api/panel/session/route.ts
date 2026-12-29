import { recordActivity } from "../../../lib/panel-activity"
import { checkOrigin, panelRoute, publicPanelRoute } from "../../../lib/panel-routes"
import { closeSession, sessionCookie } from "../../../lib/panel-session"
import { exactBody } from "../../../lib/notification-routes"
import { invalidCredentials, logIn } from "../../../services/panel/access"
import { withTransaction } from "../../../services/order-state-transitions"

export const POST = publicPanelRoute(async ({ pool, req, res, reference }) => {
  const { email, password, client } = exactBody(req, ["email", "password", "client"]) ?? {}
  if (
    typeof email !== "string" || email.length > 255 || email.includes("\0") ||
    typeof password !== "string" || password.length > 128 ||
    (client !== "web" && client !== "android")
  ) {
    // Another code would tell this merchant from one that does not exist.
    throw invalidCredentials()
  }
  if (client === "web") checkOrigin(req)
  const { me, token } = await logIn(pool, { email, password, client, reference })
  if (client === "web") res.setHeader("Set-Cookie", sessionCookie(token))
  res.json({ me, token: client === "android" ? token : null })
})

export const DELETE = panelRoute("any", async ({ pool, res, session, reference }) => {
  const actorId = session.user.id
  await withTransaction(pool, async (client) => {
    await closeSession(client, session.id)
    await recordActivity(client, {
      actorId, action: "session.closed", target: actorId, result: "succeeded", reference,
    })
  })
  res.setHeader("Set-Cookie", sessionCookie(null))
  res.status(204).end()
})
