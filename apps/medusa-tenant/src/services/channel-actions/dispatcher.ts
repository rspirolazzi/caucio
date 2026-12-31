import type { Pool, PoolClient } from "pg"
import { wakeDispatcher } from "../notifications/dispatcher"
import { insertActionFailed, insertExpiring } from "../notifications/events"
import {
  advances,
  applyTransitionWithClient,
  loadFlow,
  type OrderRow,
  translateStatus,
  withTransaction,
} from "../order-state-transitions"
import type { Actor } from "../order-state-types"
import { CONNECTED, DECIDING } from "./conditions"
import {
  type ActionAnswer,
  type ActionRequest,
  type ChannelGatewayClient,
  channelGatewayFromEnv,
} from "./gateway-client"
import { type ActionKind, deliveryOf, type Decision, outcomeOf, retryAfter, WITHOUT_CODE } from "./rules"
import { closeAction, closeOutdated, settledBy } from "./store"

/** Longer than a request to the gateway, so that a live sender never loses its lease. */
const LEASE = "40 seconds"
/** A slow channel must not stop the answers to the others. */
const MAX_SENDERS = 4
/** The clock of the channel is not exactly ours. */
const GRACE = "5 seconds"
/** A bit less than a minute, so that the job of every minute always finds it due. */
const REVIEW_MS = 50_000
/** After this, nobody expects to know what happened with an expired order. */
const REVIEW_DURING = "1 day"

const TARGET: Partial<Record<ActionKind, string>> = {
  accept: "IN_PREPARATION",
  reject: "CANCELLED",
  cancel: "CANCELLED",
}

interface ClaimedAction {
  id: string
  order_id: string
  kind: ActionKind
  attempts: number
  created_at: Date
  minutes: number | null
  reason: string | null
  item_ids: string[] | null
  requested_by: string
  requested_by_type: Actor["type"]
  channel: string
  external_order_id: string
  fulfilment: Record<string, unknown> | null
}

function log(event: string, fields: Record<string, unknown>): void {
  console.log(JSON.stringify({ event, tenant_id: process.env.TENANT_ID, ...fields }))
}

function logFailure(event: string, error: unknown): void {
  // Only the name and code: the message of a database error can carry data of a buyer.
  const { name, code } = (error ?? {}) as { name?: unknown; code?: unknown }
  console.error(JSON.stringify({ event, tenant_id: process.env.TENANT_ID, error: name, code }))
}

/** An answer to a new order is not sent after its deadline: the channel is asked instead. */
const SENDABLE = `NOT (action.expires_at <= now() AND EXISTS (
  SELECT 1 FROM "order" late WHERE late.id = action.order_id AND late.respond_by <= now()
     AND late.canonical_status = 'CREATED'))`

/** First the answers to new orders, then the cancellations, then the rest. */
async function claimAction(pool: Pool): Promise<ClaimedAction | undefined> {
  const claimed = await pool.query<ClaimedAction>(
    `WITH claimed AS (
       UPDATE channel_action
          SET status = 'sending', locked_until = now() + interval '${LEASE}',
              attempts = attempts + 1
        WHERE id = (
          SELECT action.id FROM channel_action action
           WHERE ((action.status = 'pending' AND action.next_attempt_at <= now())
                  -- Its process stopped in the middle.
                  OR (action.status = 'sending' AND action.locked_until <= now()))
             AND ${SENDABLE}
           ORDER BY CASE WHEN action.kind IN ('accept', 'reject') THEN 0
                         WHEN action.kind = 'cancel' THEN 1 ELSE 2 END,
                    action.next_attempt_at
           LIMIT 1
           FOR UPDATE SKIP LOCKED
        )
       RETURNING *
     )
     SELECT claimed.*, o.channel, o.external_order_id, o.fulfilment
       FROM claimed JOIN "order" o ON o.id = claimed.order_id`
  )
  return claimed.rows[0]
}

async function buildRequest(pool: Pool, action: ClaimedAction): Promise<ActionRequest> {
  const request: ActionRequest = {
    action_id: action.id,
    attempt: action.attempts,
    requested_at: action.created_at.toISOString(),
    kind: action.kind,
    delivery_by: deliveryOf(action.fulfilment),
  }
  if (action.minutes !== null) request.minutes = action.minutes
  if (action.reason && action.reason !== WITHOUT_CODE) request.reason = action.reason
  if (action.item_ids?.length) request.item_ids = action.item_ids
  if (action.channel === "pedidosya") {
    const items = await pool.query<{ item: unknown }>(
      `SELECT item.metadata->'channel_item' AS item
         FROM "order" o
         JOIN order_item detail ON detail.order_id = o.id AND detail.version = o.version
         JOIN order_line_item item ON item.id = detail.item_id
        WHERE o.id = $1 AND detail.deleted_at IS NULL AND item.deleted_at IS NULL
          AND jsonb_typeof(item.metadata->'channel_item') = 'object'
        ORDER BY (item.metadata->>'position')::int`,
      [action.order_id]
    )
    request.items = items.rows.map(({ item }) => item)
  }
  return request
}

async function lockOrder(client: PoolClient, orderId: string): Promise<OrderRow> {
  const found = await client.query<OrderRow>(
    `SELECT id, canonical_status, state_catalog_version, channel
       FROM "order" WHERE id = $1 FOR UPDATE`,
    [orderId]
  )
  return found.rows[0]
}

/** Move the order, unless it is already there or further. */
async function advance(
  client: PoolClient,
  order: OrderRow,
  status: string,
  change: { actor: Actor; channel: string; reason?: string | null }
): Promise<void> {
  const flow = await loadFlow(client, order.state_catalog_version)
  const target = translateStatus(flow, status)
  if (!advances(flow, order.canonical_status, target)) return
  await applyTransitionWithClient(client, order, target, { ...change, skipsSteps: true })
  order.canonical_status = target
}

const byChannel = (order: OrderRow) => ({
  actor: { type: "system", id: "system" } as Actor,
  channel: order.channel ?? "channel",
})
const byPerson = (action: Pick<ClaimedAction, "requested_by" | "requested_by_type" | "reason">) => ({
  actor: { type: action.requested_by_type, id: action.requested_by } as Actor,
  channel: "panel",
  reason: action.reason,
})

async function finish(pool: Pool, action: ClaimedAction, answer: ActionAnswer): Promise<void> {
  const status = await withTransaction(pool, async (client) => {
    // Always the order first, as everybody else, so that nobody waits for each other.
    const order = await lockOrder(client, action.order_id)
    const current = await client.query(
      `SELECT 1 FROM channel_action
        WHERE id = $1 AND status = 'sending' AND attempts = $2 FOR UPDATE`,
      [action.id, action.attempts]
    )
    // It lost its lease and another sender has it.
    if (!current.rowCount) return null

    if (answer.result === "confirmed") {
      await closeAction(client, action.id, "confirmed", null, answer.notified)
      const target = TARGET[action.kind]
      if (target) await advance(client, order, target, byPerson(action))
      // A notice of an order that this just cancelled.
      await closeOutdated(client, order.id, order.canonical_status)
      return "confirmed"
    }
    if (answer.result === "retry") {
      // Meanwhile the channel could have told what happened.
      const outcome = await settledBy(client, order.id, action.kind, order.canonical_status)
      if (outcome) {
        await closeAction(client, action.id, outcome, "CHANNEL_ORDER_CHANGED")
        return outcome
      }
      const seconds = Math.max(retryAfter(action.kind, action.attempts), answer.afterSeconds ?? 0)
      const again = await client.query(
        `UPDATE channel_action
            SET status = 'pending', locked_until = NULL, error_code = $3,
                next_attempt_at = now() + make_interval(secs => $2)
          WHERE id = $1 AND now() + make_interval(secs => $2) < expires_at`,
        [action.id, seconds, answer.code.slice(0, 64)]
      )
      if (again.rowCount) return "pending"
    }
    const closed = answer.result === "refused" ? "refused" : "failed"
    await closeAction(client, action.id, closed, answer.code)
    if (answer.result === "refused" && answer.status) {
      await advance(client, order, answer.status, byChannel(order))
      await closeOutdated(client, order.id, order.canonical_status)
    }
    await insertActionFailed(client, {
      actionId: action.id,
      attempt: action.attempts,
      orderId: action.order_id,
      salesChannel: action.channel,
      reason: answer.code,
    })
    return closed
  })
  if (!status) return
  log("channel_action", {
    action_id: action.id,
    order_id: action.order_id,
    channel: action.channel,
    kind: action.kind,
    attempt: action.attempts,
    status,
    code: answer.result === "confirmed" ? null : answer.code,
  })
  if (status !== "pending") void wakeDispatcher(pool)
}

/** False when there was nothing to send. */
async function sendNext(pool: Pool, gateway: ChannelGatewayClient | null): Promise<boolean> {
  const action = await claimAction(pool)
  if (!action) return false
  const answer: ActionAnswer = gateway
    ? await gateway.send(action.channel, action.external_order_id, await buildRequest(pool, action))
    : { result: "retry", code: "CHANNEL_UNAVAILABLE", afterSeconds: null }
  await finish(pool, action, answer)
  return true
}

/** The moment from which an order is about to expire: a third of its time is left. */
export const EXPIRING_AT = `(o.respond_by - (o.respond_by - o.created_at) / 3)`

const WAITING = `o.canonical_status = 'CREATED' AND ${CONNECTED}`

async function noticeExpiring(pool: Pool): Promise<void> {
  const found = await pool.query<{ id: string; channel: string }>(
    `SELECT o.id, o.channel FROM "order" o
      WHERE o.respond_by > now() AND ${EXPIRING_AT} <= now() AND ${WAITING} AND NOT ${DECIDING}
        AND NOT EXISTS (SELECT 1 FROM notification_event event
                         WHERE event.dedupe_key = 'expiring:' || o.id)`
  )
  for (const { id, channel } of found.rows) await insertExpiring(pool, id, channel)
}

/** When each expired order was last asked for. Forgetting it only asks once more. */
const reviewed = new Map<string, number>()

/** What the channel says about an order that was not answered in time. */
async function reviewExpired(pool: Pool, gateway: ChannelGatewayClient | null): Promise<void> {
  const found = await pool.query<{ id: string; channel: string; external_order_id: string }>(
    `SELECT o.id, o.channel, o.external_order_id FROM "order" o
      WHERE o.respond_by <= now() - interval '${GRACE}'
        AND o.respond_by > now() - interval '${REVIEW_DURING}' AND ${WAITING}
        AND NOT EXISTS (SELECT 1 FROM channel_action sending
                         WHERE sending.order_id = o.id AND sending.status = 'sending'
                           AND sending.locked_until > now())
      ORDER BY o.respond_by`
  )
  const now = Date.now()
  for (const [id, at] of reviewed) if (now - at >= REVIEW_MS) reviewed.delete(id)
  for (const { id, channel, external_order_id } of found.rows) {
    if (reviewed.has(id)) continue
    reviewed.set(id, now)
    const state = (await gateway?.getOrder(channel, external_order_id)) ?? null
    // Rappi does not tell an expired order from one that it does not offer any more.
    const status = state?.status ?? (state?.raw_status === "NOT_OFFERED" ? "FAILED" : null)
    await withTransaction(pool, async (client) => {
      const order = await lockOrder(client, id)
      if (order.canonical_status !== "CREATED") return
      const left = await client.query<ClaimedAction & { kind: Decision }>(
        `SELECT id, kind, reason, requested_by, requested_by_type FROM channel_action
          WHERE order_id = $1 AND kind IN ('accept', 'reject')
            AND (status = 'pending' OR (status = 'sending' AND locked_until <= now()))
            FOR UPDATE`,
        [id]
      )
      const action = left.rows[0]
      if (!status || status === "CREATED") {
        if (action) await closeAction(client, action.id, "obsolete", "ORDER_EXPIRED")
        return
      }
      const outcome = action && outcomeOf(action.kind, status)
      await advance(client, order, status, outcome === "confirmed" ? byPerson(action) : byChannel(order))
      await closeOutdated(client, id, order.canonical_status)
    })
    log("channel_order_expired", { order_id: id, channel, status, raw_status: state?.raw_status ?? null })
    if (status) void wakeDispatcher(pool)
  }
}

/** Milliseconds until something else has to be done. Null if nothing is waiting. */
async function untilNext(pool: Pool): Promise<number | null> {
  const found = await pool.query<{ ms: number | null }>(
    `SELECT (extract(epoch FROM min(moment) - now()) * 1000)::float8 AS ms FROM (
       SELECT CASE WHEN action.status = 'pending' THEN action.next_attempt_at
                   ELSE action.locked_until END AS moment
         FROM channel_action action
        WHERE action.status IN ('pending', 'sending') AND ${SENDABLE}
       UNION ALL
       SELECT moment FROM "order" o,
              LATERAL (VALUES (${EXPIRING_AT}), (o.respond_by + interval '${GRACE}')) due(moment)
        WHERE o.respond_by > now() - interval '${GRACE}' AND ${WAITING} AND moment > now()
     ) waiting`
  )
  const { ms } = found.rows[0]
  return ms === null ? null : Math.max(0, ms)
}

/** Do everything that is due now. */
export async function runChannelActions(
  pool: Pool,
  gateway: ChannelGatewayClient | null = channelGatewayFromEnv()
): Promise<void> {
  while (await sendNext(pool, gateway)) {
    // Until there is nothing else to send.
  }
  await noticeExpiring(pool)
  await reviewExpired(pool, gateway)
}

let senders = 0
let timer: NodeJS.Timeout | undefined

async function schedule(pool: Pool): Promise<void> {
  try {
    const wait = await untilNext(pool)
    clearTimeout(timer)
    // The job of every minute looks at what is further.
    if (wait === null || wait > 60_000) return
    timer = setTimeout(() => wakeChannelActions(pool), wait + 20).unref()
  } catch (error) {
    logFailure("channel_action_schedule_failed", error)
  }
}

/** In the background. It never rejects, and nobody waits for it. */
export function wakeChannelActions(pool: Pool): void {
  // Each sender looks for more work before it ends, and then the timer is set again.
  if (senders >= MAX_SENDERS) return
  senders += 1
  void runChannelActions(pool)
    .catch((error) => logFailure("channel_action_dispatch_failed", error))
    .finally(() => {
      senders -= 1
      void schedule(pool)
    })
}
