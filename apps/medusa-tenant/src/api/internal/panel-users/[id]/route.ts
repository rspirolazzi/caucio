import {
  logPanelUser,
  panelUserRoute,
  readBody,
  readId,
  readRole,
} from "../../../../lib/panel-user-routes"
import { changeRole, revokePanelUser } from "../../../../lib/panel-users"

export const PATCH = panelUserRoute(async ({ pool, req, res }) => {
  const id = readId(req.params.id)
  const body = readBody(req, "role", "expected_role")
  const change = { role: readRole(body.role), expected: readRole(body.expected_role) }
  const user = await changeRole(pool, id, change)
  logPanelUser("panel_user_role_changed", id)
  res.json(user)
})

export const DELETE = panelUserRoute(async ({ pool, req, res }) => {
  const id = readId(req.params.id)
  await revokePanelUser(pool, id)
  logPanelUser("panel_user_revoked", id)
  res.status(204).end()
})
