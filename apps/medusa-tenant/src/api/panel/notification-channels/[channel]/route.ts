import { invalidRequest, panelRoute, readPanelBody } from "../../../../lib/panel-routes"
import { pauseOrResume, readChannel } from "../../../../services/panel/channels"

export const PATCH = panelRoute("admin", async (context) => {
  const { req, res } = context
  const channel = readChannel(req.params.channel)
  const { is_enabled: enabled } = readPanelBody(req, "is_enabled")
  if (typeof enabled !== "boolean") throw invalidRequest("is_enabled has to be a boolean")
  res.json(await pauseOrResume(context, channel, enabled))
})
