import type { ActionKind, DeliveryBy } from "./rules"

/**
 * The gateway can need several calls to the channel, of 4 seconds each: a token, the state of the
 * order and the action.
 */
const TIMEOUT_MS = 25_000

export interface ActionRequest {
  action_id: string
  attempt: number
  /** Only to measure how long the confirmation took. */
  requested_at: string
  kind: ActionKind
  delivery_by: DeliveryBy
  minutes?: number
  reason?: string
  item_ids?: string[]
  items?: unknown[]
}

export type ActionAnswer =
  | { result: "confirmed"; notified: boolean }
  /** `status` is the state that the channel reports, if it is known. */
  | { result: "refused"; code: string; status: string | null; rawStatus: string | null }
  /** Nobody knows if it arrived. */
  | { result: "retry"; code: string; afterSeconds: number | null }
  | { result: "failed"; code: string }

export interface ChannelOrderState {
  raw_status: string
  status: string | null
}

export const NOT_CONNECTED = "CHANNEL_NOT_CONNECTED"
const UNAVAILABLE = "CHANNEL_UNAVAILABLE"

export class ChannelGatewayClient {
  private readonly baseUrl: string
  private readonly token: string

  constructor(options: { baseUrl: string; token: string }) {
    this.baseUrl = options.baseUrl.replace(/\/$/, "")
    this.token = options.token
  }

  /** Null if there was no answer, or it was not one of ours. */
  private async request(
    channel: string,
    orderId: string,
    body?: ActionRequest
  ): Promise<{ status: number; data: Record<string, unknown>; retryAfter: string | null } | null> {
    const path = `/internal/channels/${encodeURIComponent(channel)}/orders/${encodeURIComponent(orderId)}`
    try {
      const response = await fetch(`${this.baseUrl}${path}${body ? "/actions" : ""}`, {
        method: body ? "POST" : "GET",
        headers: {
          "X-Notifications-Token": this.token,
          ...(body && { "Content-Type": "application/json" }),
        },
        body: body && JSON.stringify(body),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      })
      const data = await response.json()
      if (typeof data !== "object" || data === null) return null
      return { status: response.status, data, retryAfter: response.headers.get("Retry-After") }
    } catch {
      return null
    }
  }

  async send(channel: string, orderId: string, action: ActionRequest): Promise<ActionAnswer> {
    const answer = await this.request(channel, orderId, action)
    if (!answer) return { result: "retry", code: UNAVAILABLE, afterSeconds: null }
    const { status, data, retryAfter } = answer
    const text = (name: string) => (typeof data[name] === "string" ? (data[name] as string) : null)
    if (status === 200 && data.result === "confirmed") {
      return { result: "confirmed", notified: data.notified === true }
    }
    if (status === 200 && data.result === "refused") {
      return {
        result: "refused",
        code: text("error_code") ?? "CHANNEL_REFUSED",
        status: text("status"),
        rawStatus: text("raw_status"),
      }
    }
    if (status === 409 || status === 422) {
      return { result: "failed", code: text("code") ?? "CHANNEL_REFUSED" }
    }
    // A wrong token is a problem of the platform, and says nothing about the action.
    const code = text("code")
    return {
      result: "retry",
      code: code?.startsWith("CHANNEL_") ? code : UNAVAILABLE,
      afterSeconds: retryAfter && /^\d{1,4}$/.test(retryAfter) ? Number(retryAfter) : null,
    }
  }

  /** Null if it could not be known. */
  async getOrder(channel: string, orderId: string): Promise<ChannelOrderState | null> {
    const answer = await this.request(channel, orderId)
    if (answer?.status !== 200 || typeof answer.data.raw_status !== "string") return null
    const { raw_status, status } = answer.data
    return { raw_status, status: typeof status === "string" ? status : null }
  }
}

/** Null in a container from before the real channels. */
export function channelGatewayFromEnv(): ChannelGatewayClient | null {
  const baseUrl = process.env.CHANNEL_GATEWAY_URL
  const token = process.env.NOTIFICATIONS_GATEWAY_TOKEN
  return baseUrl && token ? new ChannelGatewayClient({ baseUrl, token }) : null
}
