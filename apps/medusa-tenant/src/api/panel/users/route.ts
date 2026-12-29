import { panelRoute, readPanelBody } from "../../../lib/panel-routes"
import { readEmail, readRole } from "../../../lib/panel-user-routes"
import { createPanelUser, listPanelUsers, MAX_PANEL_USERS } from "../../../lib/panel-users"
import { generateTemporaryPassword } from "../../../lib/passwords"
import { asMerchant } from "../../../services/panel/users"

export const GET = panelRoute("admin", async ({ pool, res }) => {
  res.json({ items: await listPanelUsers(pool), limit: MAX_PANEL_USERS })
})

export const POST = panelRoute("admin", async (context) => {
  const { pool, req, res } = context
  const body = readPanelBody(req, "email", "role")
  const person = { email: readEmail(body.email), role: readRole(body.role) }
  // It leaves only in this answer.
  const password = generateTemporaryPassword()
  const user = await asMerchant(context, { action: "user.created" }, (author) =>
    createPanelUser(pool, { ...person, password }, author)
  )
  res.status(201).json({ user, temporary_password: password })
})
