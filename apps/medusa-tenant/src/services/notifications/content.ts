import labels from "../../i18n/es-AR.json"
import type { DispatchedEventType, OrderEventType } from "./events"
import type { NotificationChannel } from "./gateway-client"

export interface OrderContentInput {
  eventType: OrderEventType
  channel: NotificationChannel
  merchantName: string
  orderReference: string
  statusLabel: string
  trackingUrl: string | null
}

export interface NotificationContent {
  subject: string
  body: string
  action_url?: string
}

const SUBJECT_MAX = 200
// With its escaped characters, a message still fits in the 4000 of the gateway.
const VALUE_MAX = 120

export function escapeHtml(value: string): string {
  const entities: Record<string, string> = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }
  return value.replace(/[&<>"']/g, (character) => entities[character])
}

/** Values are inserted once: one that looks like a placeholder stays as text. */
function fill(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (placeholder, name: string) => values[name] ?? placeholder)
}

function oneLine(value: string): string {
  return value.replace(/\s+/g, " ").trim().slice(0, VALUE_MAX)
}

export type MerchantEventType = Exclude<DispatchedEventType, "order.status_changed">

export interface MerchantContentInput {
  eventType: MerchantEventType
  channel: NotificationChannel
  merchantName: string
  /** Null in the failures of ingestion. */
  orderReference: string | null
  salesChannel: string | null
  /** Only in the failures of ingestion. */
  reason: string | null
}

/** A text of the dictionary, or the fallback for a code without its own text. */
function label(key: string, fallback: string): string {
  return Object.hasOwn(labels, key) ? labels[key as keyof typeof labels] : fallback
}

/** Notices for the people who work in the business. They never have data of the buyer. */
export function merchantContent(input: MerchantContentInput): NotificationContent {
  const salesChannel = input.salesChannel ?? ""
  const values = {
    merchant: oneLine(input.merchantName),
    order: oneLine(input.orderReference ?? ""),
    channel: oneLine(
      label(`sales_channel.${salesChannel}`, salesChannel || labels["sales_channel.unknown"])
    ),
    reason: label(
      `notification.merchant.reason.${input.reason}`,
      labels["notification.merchant.reason.unknown"]
    ),
  }
  const text = fill(labels[`notification.merchant.${input.eventType}.body`], values)
  return {
    subject: fill(labels[`notification.merchant.${input.eventType}.subject`], values).slice(
      0,
      SUBJECT_MAX
    ),
    body: input.channel === "email" ? `<p>${escapeHtml(text)}</p>` : text,
  }
}

export function orderContent(input: OrderContentInput): NotificationContent {
  const values = {
    merchant: oneLine(input.merchantName),
    order: oneLine(input.orderReference),
    status: oneLine(input.statusLabel),
  }
  const subject = fill(labels[`notification.${input.eventType}.subject`], values)
  const text = fill(labels[`notification.${input.eventType}.body`], values)
  const url = input.trackingUrl
  const link = labels["notification.order.link"]
  let body = text
  if (input.channel === "email") {
    body = `<p>${escapeHtml(text)}</p>`
    if (url) body += `<p><a href="${escapeHtml(url)}">${escapeHtml(link)}</a></p>`
  } else if (input.channel !== "in_app" && url) {
    body = `${text} ${link}: ${url}`
  }
  return {
    subject: subject.slice(0, SUBJECT_MAX),
    body,
    ...(url ? { action_url: url } : {}),
  }
}
