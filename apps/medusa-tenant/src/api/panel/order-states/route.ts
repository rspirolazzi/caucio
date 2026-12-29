import { invalidRequest, panelRoute, readPanelBody } from "../../../lib/panel-routes"
import {
  changeStateFlow,
  loadStateFlow,
  readChange,
  readVersion,
} from "../../../services/panel/states"

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

export const GET = panelRoute("read", async ({ pool, res }) => {
  res.json(await loadStateFlow(pool))
})

export const POST = panelRoute("admin", async (context) => {
  const { req, res } = context
  const body = readPanelBody(req, "base_version", "change", "request_id")
  const requestId = body.request_id
  if (typeof requestId !== "string" || !UUID.test(requestId)) {
    throw invalidRequest("request_id has to be a UUID")
  }
  const saved = await changeStateFlow(context, {
    baseVersion: readVersion(body.base_version),
    change: readChange(body.change),
    requestId: requestId.toLowerCase(),
  })
  res.status(201).json(saved)
})
