import { panelRoute } from "../../../../../lib/panel-routes"
import { readId } from "../../../../../lib/panel-user-routes"
import { setTemporaryPassword } from "../../../../../lib/panel-users"
import { generateTemporaryPassword } from "../../../../../lib/passwords"
import { asMerchant } from "../../../../../services/panel/users"

export const POST = panelRoute("admin", async (context) => {
  const { pool, req, res } = context
  const target = readId(req.params.user_id)
  // It leaves only in this answer.
  const password = generateTemporaryPassword()
  const user = await asMerchant(context, { action: "user.password_reset", target }, (author) =>
    setTemporaryPassword(pool, target, password, author)
  )
  res.json({ user, temporary_password: password })
})
