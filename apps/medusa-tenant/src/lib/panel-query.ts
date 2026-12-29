import type { MedusaRequest } from "@medusajs/framework/http"
import { invalidRequest } from "./panel-routes"

type Query = Record<string, unknown>

/** A parameter that can be repeated. */
export function readList(query: Query, name: string): string[] {
  const value = query[name]
  if (value === undefined) return []
  const list: unknown[] = Array.isArray(value) ? value : [value]
  const valid = (one: unknown) => typeof one === "string" && /^\w{1,64}$/.test(one)
  if (list.length > 20 || !list.every(valid)) {
    throw invalidRequest(`${name} accepts up to 20 codes`)
  }
  return list as string[]
}

export function readDate(query: Query, name: string): string | null {
  const value = query[name]
  if (value === undefined) return null
  const pattern = /^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d{1,6})?)?(Z|[+-]\d\d:\d\d)$/
  const date = typeof value === "string" && pattern.test(value) ? new Date(value) : null
  if (!date || Number.isNaN(date.getTime())) throw invalidRequest(`${name} has to be a date and time`)
  return date.toISOString()
}

/**
 * Text to search. Null if there is nothing to search. It comes in a header because Traefik and
 * Medusa log the addresses, and this can be the name, the phone or the email of somebody.
 */
export function readSearch({ headers }: MedusaRequest): string | null {
  const value = headers["x-search"]
  if (value === undefined) return null
  let text = ""
  try {
    if (typeof value === "string") text = decodeURIComponent(value).trim()
  } catch {
    // Not encoded as an address is.
  }
  if (text.length < 2 || text.length > 100 || text.includes("\0")) {
    throw invalidRequest("X-Search needs 2 to 100 characters")
  }
  return text
}

export function readLimit(query: Query, max: number, normal = 50): number {
  const value = query.limit
  if (value === undefined) return normal
  const limit = typeof value === "string" && /^\d{1,4}$/.test(value) ? Number(value) : 0
  if (limit < 1 || limit > max) throw invalidRequest(`limit goes from 1 to ${max}`)
  return limit
}
