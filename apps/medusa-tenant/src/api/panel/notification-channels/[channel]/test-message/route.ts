import { invalidRequest, panelRoute, readPanelBody } from "../../../../../lib/panel-routes"
import { readChannel, sendTest } from "../../../../../services/panel/channels"

export const POST = panelRoute("admin", async (context) => {
  const { req, res } = context
  const channel = readChannel(req.params.channel)
  const { destination } = readPanelBody(req, "destination")
  if (typeof destination !== "string" || destination.length > 255) {
    throw invalidRequest("destination has to be a text of up to 255 characters")
  }
  res.status(202).json(await sendTest(context, channel, destination))
})
