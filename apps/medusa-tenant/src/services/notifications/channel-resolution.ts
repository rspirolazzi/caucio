import type { OrderEventType } from "./events"
import type { NotificationChannel } from "./gateway-client"

export interface ResolutionInput {
  eventType: OrderEventType
  /** Channels that are configured, enabled and have a destination. */
  available: ReadonlySet<NotificationChannel>
  /** False also when it is not known. */
  online: boolean
  /** Channels chosen by the consumer. Empty means disabled; missing, no choice. */
  preference?: readonly NotificationChannel[] | null
}

export type Resolution =
  | { channels: NotificationChannel[] }
  | { closed: "disabled"; reason: "EVENT_DISABLED" }
  | { closed: "unavailable"; reason: "NO_CHANNEL_AVAILABLE" }

/** Steps of "Resolución de canales del consumidor" in contracts/notification-rules.md. */
export function resolveChannels(input: ResolutionInput): Resolution {
  const { available, preference } = input
  if (preference ? preference.length === 0 : input.eventType === "order.created") {
    return { closed: "disabled", reason: "EVENT_DISABLED" }
  }
  const chosen = [...new Set(preference ?? [])].filter((channel) => available.has(channel))
  if (chosen.length > 0) return { channels: chosen }
  // SMS and Telegram are never used unless the consumer chose them.
  if (input.online && available.has("in_app")) return { channels: ["in_app"] }
  if (available.has("email")) return { channels: ["email"] }
  return { closed: "unavailable", reason: "NO_CHANNEL_AVAILABLE" }
}

export interface ConsumerDestinations {
  email: string | null
  phone: string | null
  telegramLinked: boolean
  hasActiveLink: boolean
}

export function availableChannels(
  enabled: ReadonlySet<NotificationChannel>,
  destinations: ConsumerDestinations
): Set<NotificationChannel> {
  const reachable: Record<NotificationChannel, boolean> = {
    in_app: destinations.hasActiveLink,
    email: Boolean(destinations.email),
    sms: Boolean(destinations.phone),
    telegram: destinations.telegramLinked,
  }
  return new Set([...enabled].filter((channel) => reachable[channel]))
}
