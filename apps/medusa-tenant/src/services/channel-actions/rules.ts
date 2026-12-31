/**
 * What each real channel admits. Contract: specs/008-channel-integrations/contracts/channel-actions.md
 */
export type Decision = "accept" | "reject" | "cancel"
/** What the channel is told after the order already moved. */
export type ChannelNotice = "ready" | "dispatched"
export type ActionKind = Decision | ChannelNotice
export type DeliveryBy = "channel" | "merchant" | "customer"

export interface Minutes {
  suggested: number
  min: number
  max: number
}

export interface Reason {
  code: string
  needs_items: boolean
}

export interface ChannelOptions {
  /** `minutes` is null if the channel does not use it. */
  accept: { minutes: Minutes | null } | null
  reject: { reasons: Reason[] } | null
  cancel: { reasons: Reason[] } | null
}

/** Rappi rejects without a code when none of its reasons is the real one. */
export const WITHOUT_CODE = "OTHER"

const reasons = (codes: string[], needsItems = false): Reason[] =>
  codes.map((code) => ({ code, needs_items: needsItems }))

const REASONS: Record<string, Reason[]> = {
  rappi: [
    ...reasons([WITHOUT_CODE]),
    ...reasons(["ITEM_OUT_OF_STOCK", "ITEM_NOT_FOUND", "ITEM_WRONG_PRICE"], true),
    ...reasons([
      "ORDER_MISSING_ADDRESS_INFORMATION",
      "ORDER_MISSING_INFORMATION",
      "ORDER_TOTAL_INCORRECT",
    ]),
  ],
  pedidosya: reasons([
    "ITEM_UNAVAILABLE", "TOO_BUSY", "CLOSED", "LATE_DELIVERY", "NO_PICKER", "UNABLE_TO_FIND",
  ]),
}

/** The limits of `channel-gateway`, for the channels that do not say theirs. */
const ANY_MINUTES = { min: 1, max: 240 }
const DEFAULT_MINUTES = 30

const positive = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) && value >= 1 ? Math.round(value) : null

function minutesOf(
  channel: string,
  deliveryBy: DeliveryBy,
  fulfilment: Record<string, unknown>
): Minutes | null {
  // Its courier has its own time.
  if (channel === "pedidosya" && deliveryBy === "channel") return null
  const told = (fulfilment.minutes ?? {}) as Record<string, unknown>
  const suggested = positive(told.suggested)
  // Without a time, Rappi uses the one of the order.
  if (channel === "rappi" && suggested === null) return null
  const min = Math.min(positive(told.min) ?? ANY_MINUTES.min, ANY_MINUTES.max)
  const max = Math.max(min, Math.min(positive(told.max) ?? ANY_MINUTES.max, ANY_MINUTES.max))
  return { suggested: Math.min(max, Math.max(min, suggested ?? DEFAULT_MINUTES)), min, max }
}

/** When it is not known, `channel-gateway` asks the channel, as for the ones that are picked up. */
export function deliveryOf(fulfilment: Record<string, unknown> | null): DeliveryBy {
  const value = fulfilment?.delivery_by
  return value === "channel" || value === "merchant" ? value : "customer"
}

export const isNotice = (kind: ActionKind): kind is ChannelNotice =>
  kind === "ready" || kind === "dispatched"

/** The state that each notice tells about. */
export const NOTICE_STATE: Record<ChannelNotice, string> = {
  ready: "READY",
  dispatched: "IN_TRANSIT",
}

/** What the channel wants to know. When only it knows who delivers, `channel-gateway` asks. */
export function noticesOf(channel: string, deliveryBy: DeliveryBy): ChannelNotice[] {
  if (channel === "rappi") return ["ready"]
  if (channel !== "pedidosya") return []
  if (deliveryBy === "customer") return ["ready", "dispatched"]
  return deliveryBy === "merchant" ? ["dispatched"] : ["ready"]
}

/** The state from which the channel does not accept a cancellation. Null if it never does. */
export function cancelLimit(channel: string, deliveryBy: DeliveryBy): string | null {
  if (channel !== "pedidosya") return null
  return deliveryBy === "merchant" ? "IN_TRANSIT" : "READY"
}

export function optionsOf(order: {
  channel: string
  fulfilment: Record<string, unknown> | null
  /** It has not been answered and there is still time. */
  waiting: boolean
  cancellable: boolean
}): ChannelOptions {
  const { channel, fulfilment, waiting, cancellable } = order
  const known = REASONS[channel] ?? []
  return {
    accept: waiting
      ? { minutes: minutesOf(channel, deliveryOf(fulfilment), fulfilment ?? {}) }
      : null,
    reject: waiting ? { reasons: known } : null,
    cancel: cancellable ? { reasons: known } : null,
  }
}

const CLOSURES = ["CANCELLED", "FAILED"]

/**
 * What happens to a decision on its way when the order is now in `status`. Null if it can still
 * be sent.
 */
export function outcomeOf(kind: Decision, status: string): "confirmed" | "obsolete" | null {
  if (status === "CREATED") return null
  const closed = CLOSURES.includes(status)
  if (kind === "accept") return closed ? "obsolete" : "confirmed"
  if (closed) return status === "CANCELLED" ? "confirmed" : "obsolete"
  return kind === "reject" ? "obsolete" : null
}

const RETRY_SECONDS = [1, 2, 5]
/** Nobody waits for a notice. After the last one, `NOTICE_PATIENCE` has ended. */
const NOTICE_RETRY_SECONDS = [10, 30, 60, 300, 900]

/** After an attempt that failed for a while. */
export const retryAfter = (kind: ActionKind, attempts: number): number =>
  isNotice(kind) ? (NOTICE_RETRY_SECONDS[attempts - 1] ?? 900) : (RETRY_SECONDS[attempts - 1] ?? 10)
