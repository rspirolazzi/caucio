export type NotificationChannel = "in_app" | "email" | "sms" | "telegram"

export type NotificationEventType =
  | "order.created"
  | "order.status_changed"
  | "order.cancelled"
  | "ingestion.failed"
  | "channel.action_failed"
  | "channel.credentials_rejected"
  | "channel.test"

export interface DeliveryRequest {
  delivery_id: string
  attempt: number
  occurred_at: string
  event_type: NotificationEventType
  channel: NotificationChannel
  recipient: {
    kind: "order" | "consumer" | "merchant"
    id: string
    email?: string
    phone?: string
    telegram_chat_id?: string
  }
  content: { subject?: string; body: string; action_url?: string }
}

export interface DeliveryResult {
  status: "pending" | "delivered" | "failed_transient" | "failed_permanent" | "failed_unknown"
  reason?: string
}

export type CredentialChannel = Exclude<NotificationChannel, "in_app">

export interface ChannelPublicConfig {
  channel: string
  configured: boolean
  sender?: string
}

/** What a browser needs to open the inbox of one order. */
export interface InboxSession {
  token: string
  application_identifier: string
  api_url: string
  socket_url: string
}

export type GatewayErrorKind = "unavailable" | "suspended" | "permanent" | "transient"

/**
 * kind tells the dispatcher what to do:
 * - unavailable: repeat the same attempt without consuming another one
 * - suspended: close the delivery as suspended
 * - permanent: close the delivery as failed
 * - transient: schedule a new attempt
 */
export class NotificationGatewayError extends Error {
  readonly kind: GatewayErrorKind
  readonly code: string

  constructor(kind: GatewayErrorKind, code: string) {
    super(`Notification gateway: ${code}`)
    this.name = "NotificationGatewayError"
    this.kind = kind
    this.code = code
  }

  /** The code to store in a delivery. */
  get reason(): string {
    // The content is ours, so a validation error can only come from the destination.
    return this.code === "VALIDATION_ERROR" ? "INVALID_RECIPIENT" : this.code.slice(0, 64)
  }
}

export interface GatewayClientOptions {
  baseUrl: string
  token: string
  timeoutMs?: number
}

function classify(status: number, code: string | undefined): NotificationGatewayError {
  if (status === 409 && code === "TENANT_SUSPENDED") {
    return new NotificationGatewayError("suspended", code)
  }
  if (status === 409 || status === 502) {
    return new NotificationGatewayError("transient", code ?? "PROVIDER_REJECTED")
  }
  // An invalid token or a rate limit says nothing about the delivery itself.
  if (status === 401 || status === 429 || status >= 500) {
    return new NotificationGatewayError("unavailable", code ?? "PROVIDER_UNAVAILABLE")
  }
  return new NotificationGatewayError("permanent", code ?? "PROVIDER_REJECTED")
}

export class NotificationGatewayClient {
  private readonly options: GatewayClientOptions

  constructor(options: GatewayClientOptions) {
    this.options = options
  }

  private async request<T>(
    method: string,
    path: string,
    body?: unknown,
    timeoutMs = this.options.timeoutMs ?? 10_000
  ): Promise<T> {
    let response: Response
    let text: string
    try {
      response = await fetch(`${this.options.baseUrl.replace(/\/$/, "")}${path}`, {
        method,
        headers: {
          "X-Notifications-Token": this.options.token,
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      })
      text = await response.text()
    } catch {
      throw new NotificationGatewayError("unavailable", "PROVIDER_UNAVAILABLE")
    }
    let data: unknown
    try {
      data = text ? JSON.parse(text) : undefined
    } catch {
      data = undefined
    }
    if (!response.ok) {
      const code = (data as { code?: unknown } | undefined)?.code
      throw Object.assign(classify(response.status, typeof code === "string" ? code : undefined), {
        status: response.status,
      })
    }
    if (data === undefined && response.status !== 204) {
      throw new NotificationGatewayError("unavailable", "PROVIDER_UNAVAILABLE")
    }
    return data as T
  }

  /** Idempotent: repeating the same delivery and attempt never sends twice. */
  async send(delivery: DeliveryRequest): Promise<{ transaction_id: string }> {
    return this.request("POST", "/deliveries", delivery)
  }

  /** Null means that the gateway has no record of that attempt. */
  async getResult(deliveryId: string, attempt: number): Promise<DeliveryResult | null> {
    try {
      return await this.request(
        "GET",
        `/deliveries/${encodeURIComponent(deliveryId)}/attempts/${attempt}`
      )
    } catch (error) {
      if ((error as { status?: number }).status === 404) return null
      throw error
    }
  }

  /** The credentials are only forwarded: they must not be stored or logged here. */
  async putCredentials(
    channel: CredentialChannel,
    actorId: string,
    credentials: unknown
  ): Promise<ChannelPublicConfig> {
    return this.request("PUT", `/channels/${channel}/credentials`, {
      actor_id: actorId,
      credentials,
    })
  }

  async deleteCredentials(channel: CredentialChannel, actorId: string): Promise<void> {
    await this.request(
      "DELETE",
      `/channels/${channel}/credentials?actor_id=${encodeURIComponent(actorId)}`
    )
  }

  /** With a short wait, because the client of the page gives up after 10 seconds. */
  async createInboxSession(orderId: string): Promise<InboxSession> {
    return this.request("POST", "/inbox-sessions", { kind: "order", id: orderId }, 5_000)
  }

  async createTelegramLink(consumerId: string): Promise<{ url: string }> {
    return this.request("POST", "/telegram-links", { consumer_id: consumerId })
  }

  /** With a short wait, because somebody is waiting for the page. */
  async isTelegramLinked(consumerId: string): Promise<boolean> {
    const result = await this.request<{ linked?: boolean }>(
      "GET",
      `/telegram-links/${encodeURIComponent(consumerId)}`,
      undefined,
      3_000
    )
    return result.linked === true
  }

  /** If the presence is unknown, the consumer counts as not connected. */
  async isOrderOnline(orderId: string): Promise<boolean> {
    try {
      const result = await this.request<{ online?: boolean }>(
        "GET",
        `/orders/${encodeURIComponent(orderId)}/presence`
      )
      return result.online === true
    } catch {
      return false
    }
  }
}

/** Null while the control plane has not enabled notifications for the tenant. */
export function gatewayClientFromEnv(): NotificationGatewayClient | null {
  const baseUrl = process.env.NOTIFICATIONS_GATEWAY_URL
  const token = process.env.NOTIFICATIONS_GATEWAY_TOKEN
  return baseUrl && token ? new NotificationGatewayClient({ baseUrl, token }) : null
}
