export interface StateDefinition {
  code: string
  label: string
  kind: "canonical" | "custom"
  is_terminal: boolean
  position: number
  replaces_code: string | null
}

export interface StateTransition {
  from: string
  to: string
}

export interface OrderStateCatalog {
  version: number
  base_version: number | null
  active: boolean
  source: "base" | "custom"
  created_by: string | null
  created_at: string
  notes: string | null
  states: StateDefinition[]
  transitions: StateTransition[]
}

export interface CatalogVersionSummary {
  version: number
  base_version: number | null
  active: boolean
  source: "base" | "custom"
  created_by: string | null
  created_at: string
  notes: string | null
}

export interface CatalogVersionList {
  items: CatalogVersionSummary[]
}

export interface CustomStateChange {
  code: string
  label: string
  action: "add" | "replace"
  after?: string | null
  replaces_code?: string | null
}

/** Only for a custom state. Without a replacement, the original comes back to its place. */
export interface StateRemoval {
  code: string
  action: "remove"
}

export type StateChange = CustomStateChange | StateRemoval

export interface CreateCatalogVersionRequest {
  client_request_id: string
  base_version: number
  states: StateChange[]
  notes?: string | null
}

export interface Actor {
  type: "system" | "user"
  id: string
}

export interface TransitionRequest {
  to_status: string
  actor: Actor
  channel?: string
  idempotency_key?: string | null
  reason?: string | null
}

export interface TransitionResponse {
  order_id: string
  from_status: string
  to_status: string
  history_id: string
  catalog_version: number
  changed_by: string
  changed_by_type: "system" | "user"
  occurred_at: string
  idempotent?: boolean
}

export interface StatusHistoryEntry {
  id: string
  order_id: string
  from_status: string | null
  to_status: string
  changed_by: string
  changed_by_type: "system" | "user"
  channel: string
  event_id: string | null
  idempotency_key: string | null
  catalog_version: number
  reason: string | null
  metadata: Record<string, unknown> | null
  occurred_at: string
}

export interface StatusHistoryList {
  items: StatusHistoryEntry[]
  next_cursor: string | null
}

export class OrderStateCatalogError extends Error {
  status: number
  code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = "OrderStateCatalogError"
    this.status = status
    this.code = code
  }
}

export class OrderStateTransitionError extends Error {
  status: number
  code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = "OrderStateTransitionError"
    this.status = status
    this.code = code
  }
}
