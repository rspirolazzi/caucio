import { panelRoute, readPanelBody } from "../../../../lib/panel-routes"
import { previewStateFlow, readChange, readVersion } from "../../../../services/panel/states"

export const POST = panelRoute("admin", async ({ pool, req, res }) => {
  const body = readPanelBody(req, "base_version", "change")
  res.json(await previewStateFlow(pool, readVersion(body.base_version), readChange(body.change)))
})
