import type { Pool } from "pg"
import { recordActivity } from "../../lib/panel-activity"
import { invalidRequest, type PanelContext } from "../../lib/panel-routes"
import type { PanelSession } from "../../lib/panel-session"
import {
  findRequest,
  getCatalog,
  lockActiveVersion,
  nextStateCode,
  previewCatalog,
  saveVersion,
} from "../order-state-catalog"
import { withTransaction } from "../order-state-transitions"
import { OrderStateCatalogError, type StateChange, type StateDefinition } from "../order-state-types"
import labels from "../../i18n/es-AR.json"

/** What a person decides. The code of a new state is not theirs to choose. */
export type FlowChange =
  | { action: "add"; label: string; after: string }
  | { action: "replace"; label: string; replaces: string }
  | { action: "remove"; code: string }

export interface StateFlow {
  version: number
  states: Array<
    Pick<StateDefinition, "code" | "label" | "kind" | "is_terminal"> & {
      /** The name of the original state in whose place it is. */
      replaces: string | null
    }
  >
}

const FIELDS = {
  add: ["action", "label", "after"],
  replace: ["action", "label", "replaces"],
  remove: ["action", "code"],
}

function readLabel(value: string): string {
  const label = value.replace(/\s+/g, " ").trim()
  if (!label || label.length > 128 || /\p{Cc}/u.test(label)) {
    throw invalidRequest("label must have between 1 and 128 characters")
  }
  return label
}

export function readChange(value: unknown): FlowChange {
  const rejected = invalidRequest("The change is not valid")
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw rejected
  const change = value as Record<string, string>
  const { action } = change
  if (!Object.hasOwn(FIELDS, action)) throw rejected
  const fields = FIELDS[action as keyof typeof FIELDS]
  if (Object.keys(change).length !== fields.length) throw rejected
  if (!fields.every((field) => typeof change[field] === "string")) throw rejected
  // The codes that do not exist are rejected later, with the flow.
  if ([change.after, change.replaces, change.code].some((code) => (code?.length ?? 0) > 64)) {
    throw rejected
  }
  return (action === "remove" ? change : { ...change, label: readLabel(change.label) }) as FlowChange
}

export function readVersion(value: unknown): number {
  if (!Number.isInteger(value) || (value as number) < 1 || (value as number) > 2_147_483_647) {
    throw invalidRequest("base_version must be a positive integer")
  }
  return value as number
}

const originalLabel = (code: string) =>
  (labels as Record<string, string>)[`order.status.${code.toLowerCase()}`] ?? code

const toFlow = (version: number, states: StateDefinition[]): StateFlow => ({
  version,
  states: states.map(({ code, label, kind, is_terminal, replaces_code }) => ({
    code,
    label,
    kind,
    is_terminal,
    replaces: replaces_code && originalLabel(replaces_code),
  })),
})

const toChange = (change: FlowChange, code: string): StateChange =>
  change.action === "remove"
    ? change
    : {
        code,
        label: change.label,
        action: change.action,
        after: change.action === "add" ? change.after : null,
        replaces_code: change.action === "replace" ? change.replaces : null,
      }

/** People tell the states apart by their names. */
function checkName(states: StateDefinition[], code: string): void {
  const name = (label: string) => label.toLocaleLowerCase("es")
  const added = states.find((state) => state.code === code)
  if (added && states.some((state) => state !== added && name(state.label) === name(added.label))) {
    throw new OrderStateCatalogError(409, "STATE_KEY_CONFLICT", "Another state has that name")
  }
}

export async function loadStateFlow(pool: Pool): Promise<StateFlow> {
  const { version, states } = await getCatalog(pool)
  return toFlow(version, states)
}

/** The same calculation as when it is saved. */
export async function previewStateFlow(
  pool: Pool,
  baseVersion: number,
  change: FlowChange
): Promise<StateFlow> {
  const code = await nextStateCode(pool)
  const states = await previewCatalog(pool, baseVersion, [toChange(change, code)])
  checkName(states, code)
  return toFlow(baseVersion, states)
}

interface SavedChange {
  baseVersion: number
  change: FlowChange
  /** One for each decision of the person. Sending it again changes nothing. */
  requestId: string
}

export async function changeStateFlow(
  { pool, session, reference }: Pick<PanelContext, "pool" | "reference"> & { session: PanelSession },
  { baseVersion, change, requestId }: SavedChange
): Promise<StateFlow> {
  const activity = { actorId: session.user.id, action: "order_states.changed", reference } as const
  try {
    return await withTransaction(pool, async (client) => {
      const active = await lockActiveVersion(client)
      const repeated = await findRequest(client, requestId)
      if (repeated) return toFlow(repeated.catalog.version, repeated.catalog.states)
      const code = await nextStateCode(client)
      const { catalog } = await saveVersion(
        client,
        active,
        {
          client_request_id: requestId,
          base_version: baseVersion,
          states: [toChange(change, code)],
        },
        session.user.id
      )
      checkName(catalog.states, code)
      await recordActivity(client, {
        ...activity,
        target: String(catalog.version),
        result: "succeeded",
      })
      return toFlow(catalog.version, catalog.states)
    })
  } catch (error) {
    if (error instanceof OrderStateCatalogError) {
      await recordActivity(pool, {
        ...activity,
        target: String(baseVersion),
        result: "rejected",
        errorCode: error.code,
      })
    }
    throw error
  }
}
