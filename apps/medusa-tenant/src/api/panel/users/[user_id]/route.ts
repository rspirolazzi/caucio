import { panelRoute, readPanelBody } from "../../../../lib/panel-routes"
import { readId, readRole } from "../../../../lib/panel-user-routes"
import { changeRole, revokePanelUser } from "../../../../lib/panel-users"
import { asMerchant } from "../../../../services/panel/users"

export const PATCH = panelRoute("admin", async (context) => {
  const { pool, req, res } = context
  const target = readId(req.params.user_id)
  const body = readPanelBody(req, "role", "expected_role")
  const change = { role: readRole(body.role), expected: readRole(body.expected_role) }
  const user = await asMerchant(context, { action: "user.role_changed", target }, (author) =>
    changeRole(pool, target, change, author)
  )
  res.json(user)
})

export const DELETE = panelRoute("admin", async (context) => {
  const { pool, req, res } = context
  const target = readId(req.params.user_id)
  await asMerchant(context, { action: "user.revoked", target }, (author) =>
    revokePanelUser(pool, target, author)
  )
  res.status(204).end()
})
