import {
  invalid,
  logPanelUser,
  panelUserRoute,
  readBody,
  readEmail,
  readRole,
} from "../../../lib/panel-user-routes"
import { createPanelUser, listPanelUsers } from "../../../lib/panel-users"
import { isAcceptablePassword } from "../../../lib/passwords"

export const GET = panelUserRoute(async ({ pool, res }) => {
  res.json({ users: await listPanelUsers(pool) })
})

export const POST = panelUserRoute(async ({ pool, req, res }) => {
  const body = readBody(req, "email", "role", "password")
  const email = readEmail(body.email)
  const role = readRole(body.role)
  if (!isAcceptablePassword(body.password)) throw invalid("The password is not valid")
  const user = await createPanelUser(pool, { email, role, password: body.password })
  logPanelUser("panel_user_created", user.id)
  res.status(201).json(user)
})
