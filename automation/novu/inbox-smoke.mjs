/**
 * Check the connection of the inbox with the same client that the tracking page uses.
 *
 * Run it after smoke.py and after every upgrade of Novu or of @novu/js. It takes about 80
 * seconds, because it waits for the first token to expire. It needs `npm ci` in
 * apps/tracking-page, and Node.js 22 or later:
 *
 *     node --env-file=apps/admin-api/.env automation/novu/inbox-smoke.mjs
 *
 * The subscribers use the "smoke-" prefix and are deleted at the end.
 */

import { randomUUID } from "node:crypto"
import { Novu } from "../../apps/tracking-page/node_modules/@novu/js/dist/esm/index.mjs"

const {
  NOVU_PUBLIC_API_URL: api,
  NOVU_PUBLIC_WS_URL: ws,
  NOVU_SECRET_KEY: key,
  NOVU_APPLICATION_IDENTIFIER: applicationIdentifier,
} = process.env
const NOTICES = 15
const TOKEN_SECONDS = 70
const TENANT = "smoke-tenant-a"
const run = randomUUID().slice(0, 8)
const order = `${TENANT}:o:${run}`
const other = `${TENANT}:o:${run}-other`
let failed = 0

function check(name, ok, detail = "") {
  if (!ok) failed++
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name} | ${detail}`)
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

async function until(probe, seconds = 15) {
  const deadline = Date.now() + seconds * 1000
  while (Date.now() < deadline) {
    if (await probe()) return true
    await sleep(200)
  }
  return false
}

async function call(method, path, body) {
  const response = await fetch(`${api}${path}`, {
    method,
    headers: { Authorization: `ApiKey ${key}`, "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  })
  if (!response.ok) throw new Error(`${method} ${path} -> ${response.status}`)
  return (await response.json().catch(() => ({}))).data
}

const online = async (id) =>
  (await call("GET", `/v2/subscribers/${encodeURIComponent(id)}`)).isOnline === true

function send(subscriberId, body) {
  const transactionId = `smoke-${randomUUID()}`
  return call("POST", "/v1/events/trigger", {
    name: "deliver-in-app",
    to: { subscriberId },
    payload: { body },
    transactionId,
    context: { tenant: TENANT },
  })
}

function open(subscriberId) {
  const received = new Map()
  let tokens = 0
  const client = new Novu({
    applicationIdentifier,
    apiUrl: api,
    socketUrl: ws,
    socketOptions: { socketType: "self-hosted" },
    useCache: false,
    getToken: async () => {
      tokens++
      const path = `/v2/subscribers/${encodeURIComponent(subscriberId)}/tokens`
      const request = { context: { tenant: TENANT }, expiresIn: TOKEN_SECONDS }
      return (await call("POST", path, request)).token
    },
  })
  client.on("notifications.notification_received", ({ result }) =>
    received.set(result.data?.text ?? result.body, Date.now())
  )
  return { client, received, tokens: () => tokens }
}

async function main() {
  const started = Date.now()
  const mine = open(order)
  const theirs = open(other)
  await Promise.all([mine.client.notifications.list(), theirs.client.notifications.list()])
  check("isOnline once connected", await until(() => online(order)))

  const times = []
  for (let n = 0; n < NOTICES; n++) {
    const sent = Date.now()
    await send(order, `notice ${n}`)
    if (await until(() => mine.received.has(`notice ${n}`), 10)) {
      times.push(mine.received.get(`notice ${n}`) - sent)
    }
  }
  times.sort((a, b) => a - b)
  check("every notice arrives", times.length === NOTICES, `${times.length} of ${NOTICES}`)
  // SC-001 of specs/004-order-notifications/spec.md.
  const p95 = times[Math.ceil(times.length * 0.95) - 1]
  check("95 % in less than 2 s", p95 < 2000, `min ${times[0]} ms, median ${times[Math.floor(times.length / 2)]} ms, p95 ${p95} ms`)
  check("nothing arrives to another order", theirs.received.size === 0, theirs.received.size)
  const special = `Juan & Co <b>"1"</b> ñ`
  await send(order, special)
  await until(() => mine.received.size > NOTICES)
  check("the text arrives as it was sent", mine.received.has(special), [...mine.received.keys()].at(-1))

  await theirs.client.signOut()
  check("isOnline is false after leaving", await until(async () => !(await online(other))))

  await sleep(Math.max(0, started + (TOKEN_SECONDS + 5) * 1000 - Date.now()))
  await send(order, "after")
  const renewed = await until(() => mine.received.has("after"))
  check("it goes on after the first token expired", renewed, `${mine.tokens()} tokens`)
  check("it is still online", await online(order))
  await mine.client.signOut()
}

try {
  await main()
} catch (error) {
  check("unexpected error", false, String(error))
} finally {
  for (const id of [order, other]) {
    await call("DELETE", `/v2/subscribers/${encodeURIComponent(id)}`).catch(() => {})
  }
}
console.log("Failed checks:", failed)
process.exit(failed ? 1 : 0)
