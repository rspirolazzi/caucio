import {
  invalid,
  logPanelUser,
  panelUserRoute,
  readBody,
  readId,
} from "../../../../../lib/panel-user-routes"
import { setTemporaryPassword } from "../../../../../lib/panel-users"
import { isAcceptablePassword } from "../../../../../lib/passwords"

export const PUT = panelUserRoute(async ({ pool, req, res }) => {
  const id = readId(req.params.id)
  const { password } = readBody(req, "password")
  if (!isAcceptablePassword(password)) throw invalid("The password is not valid")
  const user = await setTemporaryPassword(pool, id, password)
  logPanelUser("panel_user_password_reset", id)
  res.json(user)
})
