import { PanelError, panelRoute } from "../../../../../../../lib/panel-routes"
import { wakeChannelActions } from "../../../../../../../services/channel-actions/dispatcher"
import { retryAction } from "../../../../../../../services/channel-actions/store"
import { loadOrder } from "../../../../../../../services/panel/orders"

const UUID = /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/i

export const POST = panelRoute("write", async ({ pool, req, res, session }) => {
  const orderId = String(req.params.order_id)
  const actionId = String(req.params.action_id)
  if (!UUID.test(actionId)) {
    throw new PanelError(404, "CHANNEL_ACTION_NOT_FOUND", "The order has no such action")
  }
  await retryAction(pool, orderId, actionId)
  wakeChannelActions(pool)
  res.status(202).json(await loadOrder(pool, orderId, session.user.role))
})
