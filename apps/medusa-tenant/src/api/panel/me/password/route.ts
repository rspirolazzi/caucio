import { invalidRequest, panelRoute, readPanelBody } from "../../../../lib/panel-routes"
import { changeOwnPassword } from "../../../../services/panel/access"

export const PUT = panelRoute("any", async ({ pool, req, res, session, reference }) => {
  const { current_password: current, new_password: next } = readPanelBody(
    req,
    "current_password",
    "new_password"
  )
  if (typeof current !== "string" || current.length > 128) {
    throw invalidRequest("The current password is not valid")
  }
  await changeOwnPassword(pool, session, { current, next, reference })
  res.status(204).end()
})
