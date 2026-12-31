import type { Pool, PoolClient } from "pg"
import {
  type FlowState,
  loadFlow,
  type OrderRow,
  translateStatus,
  withTransaction,
} from "../order-state-transitions"
import { OrderStateTransitionError } from "../order-state-types"
import { CONNECTED, DECIDING } from "./conditions"
import {
  type ActionKind,
  cancelLimit,
  type ChannelOptions,
  type Decision,
  deliveryOf,
  isNotice,
  NOTICE_STATE,
  noticesOf,
  optionsOf,
  outcomeOf,
} from "./rules"

/** Without a deadline of the channel, how long an answer is tried. */
const PATIENCE = "2 minutes"
/** All the attempts of a notice, with the time that each one can take. */
const NOTICE_PATIENCE = "25 minutes"

const FACTS = `
  SELECT o.id, o.channel, o.canonical_status, o.state_catalog_version, o.fulfilment,
         ${CONNECTED} AS connected, ${DECIDING} AS deciding,
         COALESCE(o.respond_by <= now(), false) AS expired
    FROM "order" o WHERE o.id = $1 AND o.channel IS NOT NULL`

interface Facts {
  id: string
  channel: string
  canonical_status: string
  state_catalog_version: number
  fulfilment: Record<string, unknown> | null
  connected: boolean
  deciding: boolean
  expired: boolean
}

const refuse = (status: number, code: string, message: string) =>
  new OrderStateTransitionError(status, code, message)
const pending = () => refuse(409, "CHANNEL_ACTION_PENDING", "There is a decision on its way")

async function loadFacts(client: Pool | PoolClient, orderId: string, lock = false): Promise<Facts> {
  // Apart: after waiting for another person, one query would not see what that person decided.
  if (lock) await client.query(`SELECT 1 FROM "order" WHERE id = $1 FOR UPDATE`, [orderId])
  const found = await client.query<Facts>(FACTS, [orderId])
  if (!found.rows[0]) throw refuse(404, "ORDER_NOT_FOUND", "The order does not exist")
  return found.rows[0]
}

const CLOSURES = ["CANCELLED", "FAILED"]

const positionOf = (flow: FlowState[], code: string | null) =>
  flow.find((state) => state.code === code)?.sort_order

async function decide(client: Pool | PoolClient, order: Facts): Promise<ChannelOptions> {
  const limit = cancelLimit(order.channel, deliveryOf(order.fulfilment))
  let cancellable = false
  if (limit && order.canonical_status !== "CREATED") {
    const flow = await loadFlow(client, order.state_catalog_version)
    const now = positionOf(flow, order.canonical_status)
    const last = positionOf(flow, translateStatus(flow, limit))
    const closed = CLOSURES.includes(order.canonical_status)
    cancellable = !closed && now !== undefined && last !== undefined && now < last
  }
  return optionsOf({
    channel: order.channel,
    fulfilment: order.fulfilment,
    waiting: order.canonical_status === "CREATED" && !order.expired,
    cancellable,
  })
}

/** What can be decided now with the channel. Null if the order is not decided there. */
export async function loadOptions(pool: Pool, orderId: string): Promise<ChannelOptions | null> {
  const order = await loadFacts(pool, orderId)
  if (!order.connected) return null
  return order.deciding ? { accept: null, reject: null, cancel: null } : decide(pool, order)
}

/** Only for what a person changes: the caller has locked the order. */
export async function checkChannel(
  client: PoolClient,
  orderId: string,
  toStatus: string
): Promise<void> {
  const order = await loadFacts(client, orderId)
  if (!order.connected) return
  if (order.deciding) throw pending()
  if (order.canonical_status === "CREATED" || toStatus === "CANCELLED") {
    throw refuse(409, "CHANNEL_ACTION_REQUIRED", "This is decided with the sales channel")
  }
}

/** The order is locked and can receive this decision, whose options are returned. */
async function open<K extends Decision>(
  client: PoolClient,
  order: Facts,
  kind: K
): Promise<NonNullable<ChannelOptions[K]>> {
  if (!order.connected) {
    throw refuse(409, "CHANNEL_ACTION_NOT_ALLOWED", "The order is not decided with its channel")
  }
  if (order.deciding) throw pending()
  const option = (await decide(client, order))[kind]
  if (option) return option
  if (kind === "cancel") {
    throw refuse(409, "CHANNEL_ACTION_NOT_ALLOWED", "The channel does not admit it now")
  }
  throw order.canonical_status === "CREATED"
    ? refuse(410, "ORDER_EXPIRED", "The time to answer has ended")
    : refuse(409, "ORDER_CHANGED", "The order was already answered")
}

export interface DecisionInput {
  kind: Decision
  /** One for each decision of the person. Sending it again changes nothing. */
  key: string
  minutes: number | null
  reason: string | null
  itemIds: string[]
}

async function check(client: PoolClient, order: Facts, input: DecisionInput): Promise<void> {
  const invalid = (message: string) => refuse(422, "INVALID_REQUEST", message)
  const { kind, minutes, reason, itemIds } = input
  if (kind === "accept") {
    const { minutes: range } = await open(client, order, kind)
    if (reason !== null || itemIds.length) throw invalid("reason and item_ids are not of accept")
    if (range ? minutes === null || minutes < range.min || minutes > range.max : minutes !== null) {
      throw invalid("minutes is out of the range of the channel")
    }
    return
  }
  const { reasons } = await open(client, order, kind)
  if (minutes !== null) throw invalid("minutes is only of accept")
  const chosen = reasons.find(({ code }) => code === reason)
  if (!chosen) throw invalid("reason is not one of the channel")
  if (chosen.needs_items !== itemIds.length > 0) {
    throw invalid("item_ids is required by some reasons and not accepted by the others")
  }
  const known = await client.query<{ total: number }>(
    `SELECT count(DISTINCT item.metadata->>'external_item_id')::int AS total
       FROM "order" o
       JOIN order_item detail ON detail.order_id = o.id AND detail.version = o.version
       JOIN order_line_item item ON item.id = detail.item_id
      WHERE o.id = $1 AND detail.deleted_at IS NULL AND item.deleted_at IS NULL
        AND item.metadata->>'external_item_id' = ANY ($2)`,
    [order.id, itemIds]
  )
  if (known.rows[0].total !== itemIds.length) throw invalid("item_ids has to be of the order")
}

const EXPIRES = `COALESCE(
  (SELECT o.respond_by FROM "order" o WHERE o.id = $1 AND o.canonical_status = 'CREATED'),
  now() + interval '${PATIENCE}')`

/** Save what the person decided. The dispatcher sends it. */
export async function requestAction(
  pool: Pool,
  orderId: string,
  userId: string,
  input: DecisionInput
): Promise<void> {
  await withTransaction(pool, async (client) => {
    const order = await loadFacts(client, orderId, true)
    const repeated = await client.query(
      `SELECT 1 FROM channel_action WHERE order_id = $1 AND idempotency_key = $2`,
      [orderId, input.key]
    )
    if (repeated.rowCount) return
    await check(client, order, input)
    await client.query(
      `INSERT INTO channel_action
         (order_id, kind, requested_by, requested_by_type, idempotency_key, minutes, reason,
          item_ids, next_attempt_at, expires_at)
       VALUES ($1, $2, $3, 'user', $4, $5, $6, $7::jsonb, now(), ${EXPIRES})`,
      [
        orderId,
        input.kind,
        userId,
        input.key,
        input.minutes,
        input.reason,
        input.itemIds.length ? JSON.stringify(input.itemIds) : null,
      ]
    )
  })
}

/**
 * What the channel has to know about a change that a person made. A state of the merchant between
 * two of the platform tells nothing. The caller has locked the order, and saves both together.
 */
export async function insertNotices(
  client: PoolClient,
  order: OrderRow,
  toStatus: string,
  userId: string
): Promise<void> {
  if (CLOSURES.includes(toStatus)) return
  const facts = await loadFacts(client, order.id)
  if (!facts.connected) return
  const flow = await loadFlow(client, order.state_catalog_version)
  const from = positionOf(flow, order.canonical_status)
  const to = positionOf(flow, toStatus)
  if (from === undefined || to === undefined) return
  for (const kind of noticesOf(facts.channel, deliveryOf(facts.fulfilment))) {
    const place = positionOf(flow, translateStatus(flow, NOTICE_STATE[kind]))
    if (place === undefined || from >= place || to < place) continue
    await client.query(
      `INSERT INTO channel_action
         (order_id, kind, requested_by, requested_by_type, idempotency_key, next_attempt_at, expires_at)
       VALUES ($1, $2::varchar, $3, 'user', 'notice:' || $2, now(), now() + interval '${NOTICE_PATIENCE}')
       ON CONFLICT DO NOTHING`,
      [order.id, kind, userId]
    )
  }
}

/** The attempts are kept, so the next one asks the channel before repeating. */
export async function retryAction(pool: Pool, orderId: string, actionId: string): Promise<void> {
  await withTransaction(pool, async (client) => {
    const order = await loadFacts(client, orderId, true)
    const found = await client.query<{ kind: ActionKind; status: string; latest: boolean }>(
      `SELECT kind, status, id = (SELECT id FROM channel_action
                                   WHERE order_id = $1 ORDER BY created_at DESC, id DESC LIMIT 1) AS latest
         FROM channel_action WHERE order_id = $1 AND id = $2`,
      [orderId, actionId]
    )
    const action = found.rows[0]
    if (!action) throw refuse(404, "CHANNEL_ACTION_NOT_FOUND", "The order has no such action")
    if (action.status === "pending" || action.status === "sending") throw pending()
    if (action.status !== "failed" || !action.latest) {
      throw refuse(409, "CHANNEL_ACTION_NOT_ALLOWED", "The action cannot be tried again")
    }
    const { kind } = action
    if (isNotice(kind)) {
      if (CLOSURES.includes(order.canonical_status)) {
        throw refuse(409, "ORDER_CHANGED", "The order is closed")
      }
    } else {
      // The failure itself could have left the order without its channel.
      await open(client, { ...order, connected: true }, kind)
    }
    await client.query(
      `UPDATE channel_action
          SET status = 'pending', next_attempt_at = now(),
              expires_at = ${isNotice(kind) ? `now() + interval '${NOTICE_PATIENCE}'` : EXPIRES},
              error_code = NULL, finished_at = NULL
        WHERE order_id = $1 AND id = $2`,
      [orderId, actionId]
    )
  })
}

/**
 * What happens to an action on its way, when the order is in `status`. Null if it can still be
 * sent. The order moved before its notices, so they depend on what the channel says.
 */
export async function settledBy(
  client: PoolClient,
  orderId: string,
  kind: ActionKind,
  status: string
): Promise<"confirmed" | "obsolete" | null> {
  if (!isNotice(kind)) return outcomeOf(kind, status)
  if (CLOSURES.includes(status)) return "obsolete"
  const found = await client.query<{ channel_status: string | null; version: number }>(
    `SELECT channel_status, state_catalog_version AS version FROM "order" WHERE id = $1`,
    [orderId]
  )
  const { channel_status: told, version } = found.rows[0]
  // It said that it was closed, and the order was not.
  if (!told || CLOSURES.includes(told)) return null
  const flow = await loadFlow(client, version)
  const reported = positionOf(flow, told)
  const place = positionOf(flow, translateStatus(flow, NOTICE_STATE[kind]))
  return reported !== undefined && place !== undefined && reported >= place ? "confirmed" : null
}

/**
 * Close what no longer makes sense because the order moved. What is being sent waits for its
 * answer. The caller has locked the order.
 */
export async function closeOutdated(
  client: PoolClient,
  orderId: string,
  status: string
): Promise<void> {
  if (status === "CREATED") return
  const found = await client.query<{ id: string; kind: ActionKind }>(
    `SELECT id, kind FROM channel_action
      WHERE order_id = $1
        AND (status = 'pending' OR (status = 'sending' AND locked_until <= now()))
        FOR UPDATE`,
    [orderId]
  )
  for (const { id, kind } of found.rows) {
    const outcome = await settledBy(client, orderId, kind, status)
    if (outcome) await closeAction(client, id, outcome, "CHANNEL_ORDER_CHANGED")
  }
}

export async function closeAction(
  client: PoolClient,
  id: string,
  status: "confirmed" | "refused" | "failed" | "obsolete",
  errorCode: string | null,
  notified = status === "confirmed"
): Promise<void> {
  await client.query(
    `UPDATE channel_action
        SET status = $2::varchar, error_code = $3, notified = $4, finished_at = now(),
            next_attempt_at = NULL, locked_until = NULL
      WHERE id = $1`,
    [id, status, status === "confirmed" ? null : errorCode?.slice(0, 64), notified]
  )
}

/** Orders of the real channel that nobody finished, and that still depend on it. */
export async function countOpen(pool: Pool, channel: string): Promise<number> {
  const found = await pool.query<{ open: number }>(
    `SELECT count(*)::int AS open
       FROM "order" o
       LEFT JOIN order_state_definition state
         ON state.catalog_version = o.state_catalog_version AND state.code = o.canonical_status
      WHERE o.channel = $1 AND ${CONNECTED} AND NOT COALESCE(state.is_terminal, false)`,
    [channel]
  )
  return found.rows[0].open
}

/** Without news for this long, a notice of an open order may have been lost. */
const QUIET_AFTER = "10 minutes"
/** Older ones are orders that nobody closed, not orders that lost a notice. */
const QUIET_DURING = "7 days"
const MAX_QUIET = 50

export interface KnownOrder {
  order_id: string
  raw_status: string | null
  /** Moment of the last notice that changed it, by the clock of the channel. */
  updated_at: Date | null
}

/** To find out what the channel told and never arrived. Nothing about the buyer. */
export async function compareOrders(
  pool: Pool,
  channel: string,
  orderIds: string[]
): Promise<{ known: KnownOrder[]; quiet: Array<KnownOrder & { quiet_seconds: number }> }> {
  const columns = `o.external_order_id AS order_id, o.raw_status, o.external_updated_at AS updated_at`
  const known = await pool.query<KnownOrder>(
    `SELECT ${columns} FROM "order" o WHERE o.channel = $1 AND o.external_order_id = ANY($2::text[])`,
    [channel, orderIds]
  )
  const quiet = await pool.query<KnownOrder & { quiet_seconds: number }>(
    `SELECT ${columns}, extract(epoch FROM now() - o.updated_at)::int AS quiet_seconds
       FROM "order" o
       LEFT JOIN order_state_definition state
         ON state.catalog_version = o.state_catalog_version AND state.code = o.canonical_status
      WHERE o.channel = $1 AND ${CONNECTED} AND NOT COALESCE(state.is_terminal, false)
        AND o.updated_at <= now() - interval '${QUIET_AFTER}'
        AND o.updated_at > now() - interval '${QUIET_DURING}'
      ORDER BY o.updated_at DESC
      LIMIT ${MAX_QUIET}`,
    [channel]
  )
  return { known: known.rows, quiet: quiet.rows }
}
