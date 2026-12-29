import { invalidRequest, panelRoute, readPanelBody } from "../../../../lib/panel-routes"
import {
  getMerchantPreference,
  setMerchantPreference,
} from "../../../../services/notifications/merchant-preferences"

export const GET = panelRoute("write", async ({ pool, res, session }) => {
  res.json(await getMerchantPreference(pool, session.user.id))
})

export const PUT = panelRoute("write", async ({ pool, req, res, session }) => {
  const body = readPanelBody(req, "email_enabled", "sound_enabled")
  const { email_enabled: email, sound_enabled: sound } = body
  if (typeof email !== "boolean" || typeof sound !== "boolean") {
    throw invalidRequest("email_enabled and sound_enabled have to be true or false")
  }
  const values = { email_enabled: email, sound_enabled: sound }
  res.json(await setMerchantPreference(pool, session.user.id, values))
})
