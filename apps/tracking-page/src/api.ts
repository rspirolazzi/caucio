export interface StatusEntry {
  label: string
  occurred_at: string
}

export const EVENTS = ["order.created", "order.status_changed", "order.cancelled"] as const
export type EventType = (typeof EVENTS)[number]
export type Channel = "in_app" | "email" | "sms" | "telegram"
/** An empty list turns the event off. A missing event uses the default channels. */
export type Preferences = Partial<Record<EventType, Channel[]>>

export interface Tracking {
  merchant_name: string
  order_reference: string
  status: StatusEntry
  history: StatusEntry[]
  channels: { channel: Channel; needs_linking: boolean }[]
  preferences: Preferences
}

/** Where the inbox of the order is, and a token that expires in minutes. */
export interface InboxSession {
  token: string
  application_identifier: string
  api_url: string
  socket_url: string
}

export interface Link {
  slug: string
  token: string
}

/** unavailable is final, rejected needs another choice and error can be retried. */
export type Result<T> =
  | { kind: "ok"; value: T }
  | { kind: "unavailable" }
  | { kind: "rejected" }
  | { kind: "error" }

/** The link is /{slug}#{token}. Null when it is incomplete. */
export function readLink(location: Pick<Location, "pathname" | "hash">): Link | null {
  const slug = /^\/([a-z0-9][a-z0-9-]*)\/?$/.exec(location.pathname)?.[1]
  const token = location.hash.slice(1)
  return slug && /^[\w.-]+$/.test(token) ? { slug, token } : null
}

async function request<T>(
  link: Link,
  path: string,
  method: string,
  body?: unknown
): Promise<Result<T>> {
  try {
    const response = await fetch(`/api/${link.slug}/tracking${path}`, {
      method,
      headers: {
        "X-Tracking-Token": link.token,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    })
    // The API of an unknown or suspended merchant is not published: 404.
    if (response.status === 410 || response.status === 404) return { kind: "unavailable" }
    if (response.status === 422) return { kind: "rejected" }
    if (!response.ok) return { kind: "error" }
    return { kind: "ok", value: (await response.json()) as T }
  } catch {
    return { kind: "error" }
  }
}

export function fetchTracking(link: Link): Promise<Result<Tracking>> {
  return request(link, "", "GET")
}

/** Replaces every preference. */
export function savePreferences(link: Link, preferences: Preferences): Promise<Result<Preferences>> {
  return request(link, "/preferences", "PUT", preferences)
}

export function requestInboxSession(link: Link): Promise<Result<InboxSession>> {
  return request(link, "/inbox-session", "POST")
}

export async function requestTelegramLink(link: Link): Promise<Result<{ url: string }>> {
  const result = await request<{ url: string }>(link, "/telegram-link", "POST")
  // It becomes a link of the page, so only the address of Telegram is accepted.
  if (result.kind === "ok" && !result.value.url.startsWith("https://t.me/")) return { kind: "error" }
  return result
}
