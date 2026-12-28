import {
  invalid,
  panelUserRoute,
  readBody,
  readEmail,
} from "../../../../lib/panel-user-routes"
import { changePassword } from "../../../../lib/panel-users"
import { isAcceptablePassword } from "../../../../lib/passwords"

/** For the panel of the merchant, which has to limit the attempts. */
export const POST = panelUserRoute(async ({ pool, req, res }) => {
  const body = readBody(req, "email", "current_password", "new_password")
  const { current_password: current, new_password: next } = body
  const email = readEmail(body.email)
  if (typeof current !== "string" || current.length > 128) throw invalid("The current password is not valid")
  if (!isAcceptablePassword(next) || next === current) throw invalid("The new password is not valid")
  await changePassword(pool, { email, current, next })
  res.status(204).end()
})
