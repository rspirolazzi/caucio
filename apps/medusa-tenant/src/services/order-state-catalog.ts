import type { Pool, PoolClient } from "pg"
import labels from "../i18n/es-AR.json"
import {
  OrderStateCatalogError,
  type CatalogVersionList,
  type CatalogVersionSummary,
  type CreateCatalogVersionRequest,
  type OrderStateCatalog,
  type CustomStateChange,
  type StateChange,
  type StateDefinition,
  type StateTransition,
} from "./order-state-types"
import { buildEdges, withTransaction } from "./order-state-transitions"

const RESERVED_CODES = new Set(["CREATED", "CANCELLED", "FAILED"])
const CODE_PATTERN = /^[A-Z][A-Z0-9_]*$/

interface VersionRow {
  version: number
  base_version: number | null
  is_active: boolean
  source: "base" | "custom"
  client_request_id: string | null
  created_by: string | null
  created_at: Date | string
  notes: string | null
}

export interface DefinitionRow {
  code: string
  label_key: string | null
  label: string | null
  kind: "canonical" | "custom"
  is_terminal: boolean
  sort_order: number
  replaces_code: string | null
}

function toIso(value: Date | string): string {
  return value instanceof Date ? value.toISOString() : new Date(value).toISOString()
}

function canonicalLabel(labelKey: string | null, code: string): string {
  if (labelKey && (labels as Record<string, string>)[labelKey]) {
    return (labels as Record<string, string>)[labelKey]
  }
  return code
}

function toStateDefinition(row: DefinitionRow, position: number): StateDefinition {
  return {
    code: row.code,
    label:
      row.kind === "canonical"
        ? canonicalLabel(row.label_key, row.code)
        : row.label ?? row.code,
    kind: row.kind,
    is_terminal: row.is_terminal,
    position,
    replaces_code: row.replaces_code,
  }
}

async function loadDefinitions(
  client: PoolClient | Pool,
  version: number
): Promise<DefinitionRow[]> {
  const result = await client.query(
    `SELECT code, label_key, label, kind, is_terminal, sort_order, replaces_code
       FROM order_state_definition
      WHERE catalog_version = $1
      ORDER BY sort_order ASC, code ASC`,
    [version]
  )
  return result.rows as DefinitionRow[]
}

/** Label of every state of one catalog version, by code. */
export async function loadStateLabels(
  client: PoolClient | Pool,
  version: number
): Promise<Map<string, string>> {
  const rows = await loadDefinitions(client, version)
  return new Map(rows.map((row, index) => [row.code, toStateDefinition(row, index).label]))
}

async function loadTransitions(
  client: PoolClient | Pool,
  version: number
): Promise<StateTransition[]> {
  const result = await client.query(
    `SELECT from_code, to_code FROM order_state_transition
      WHERE catalog_version = $1
      ORDER BY from_code, to_code`,
    [version]
  )
  return result.rows.map((row) => ({
    from: row.from_code as string,
    to: row.to_code as string,
  }))
}

async function catalogFromVersion(
  client: PoolClient | Pool,
  version: VersionRow
): Promise<OrderStateCatalog> {
  const definitions = await loadDefinitions(client, version.version)
  const transitions = await loadTransitions(client, version.version)
  return {
    version: version.version,
    base_version: version.base_version,
    active: version.is_active,
    source: version.source,
    created_by: version.created_by,
    created_at: toIso(version.created_at),
    notes: version.notes,
    states: definitions.map((definition, index) =>
      toStateDefinition(definition, index + 1)
    ),
    transitions,
  }
}

async function findVersion(
  client: PoolClient | Pool,
  version?: number | null
): Promise<VersionRow> {
  const result = version
    ? await client.query(
        `SELECT * FROM order_state_catalog_version WHERE version = $1 LIMIT 1`,
        [version]
      )
    : await client.query(
        `SELECT * FROM order_state_catalog_version WHERE is_active LIMIT 1`
      )
  const row = result.rows[0] as VersionRow | undefined
  if (!row) {
    throw new OrderStateCatalogError(404, "STATE_NOT_FOUND", "Order state catalog not found")
  }
  return row
}

export async function getCatalog(
  pool: Pool,
  version?: number | null
): Promise<OrderStateCatalog> {
  return catalogFromVersion(pool, await findVersion(pool, version))
}

export async function getActiveVersion(pool: Pool | PoolClient): Promise<number> {
  const result = await pool.query(
    `SELECT version FROM order_state_catalog_version WHERE is_active LIMIT 1`
  )
  const version = result.rows[0]?.version as number | undefined
  if (!version) {
    throw new OrderStateCatalogError(404, "STATE_NOT_FOUND", "No active order state catalog")
  }
  return version
}

export async function listVersions(pool: Pool): Promise<CatalogVersionList> {
  const result = await pool.query(
    `SELECT version, base_version, is_active, source, created_by, created_at, notes
       FROM order_state_catalog_version
      ORDER BY version DESC`
  )
  const items = (result.rows as VersionRow[]).map<CatalogVersionSummary>((row) => ({
    version: row.version,
    base_version: row.base_version,
    active: row.is_active,
    source: row.source,
    created_by: row.created_by,
    created_at: toIso(row.created_at),
    notes: row.notes,
  }))
  return { items }
}

function makeDefinition(
  change: CustomStateChange,
  position: number,
  isTerminal: boolean,
  replacesCode: string | null
): DefinitionRow {
  return {
    code: change.code,
    label_key: null,
    label: change.label,
    kind: "custom",
    is_terminal: isTerminal,
    sort_order: position,
    replaces_code: replacesCode,
  }
}

/** Takes a custom state out, and returns the original that it had replaced. */
function removeState(definitions: DefinitionRow[], code: string): void {
  const index = definitions.findIndex((row) => row.code === code)
  if (index < 0 || definitions[index].kind !== "custom") {
    throw new OrderStateCatalogError(
      422,
      "INVALID_STATE_CATALOG",
      "Only a custom state of the catalog can be removed"
    )
  }
  const { replaces_code: original, is_terminal, sort_order } = definitions[index]
  const restored: DefinitionRow[] = original
    ? [
        {
          code: original,
          label_key: `order.status.${original.toLowerCase()}`,
          label: null,
          kind: "canonical",
          is_terminal,
          sort_order,
          replaces_code: null,
        },
      ]
    : []
  definitions.splice(index, 1, ...restored)
}

export function applyChanges(
  baseDefinitions: DefinitionRow[],
  changes: StateChange[]
): DefinitionRow[] {
  const definitions = baseDefinitions.map((definition) => ({ ...definition }))
  const labelsSeen = new Set<string>()

  for (const change of changes) {
    if (change.action === "remove") {
      removeState(definitions, change.code)
      continue
    }
    if (!change.code || change.code.length > 64 || !CODE_PATTERN.test(change.code)) {
      throw new OrderStateCatalogError(
        422,
        "INVALID_STATE_CATALOG",
        "State codes must match ^[A-Z][A-Z0-9_]*$ and be at most 64 characters"
      )
    }
    if (!change.label || change.label.trim().length === 0) {
      throw new OrderStateCatalogError(
        422,
        "INVALID_STATE_CATALOG",
        "Custom states require a non-empty label"
      )
    }
    if (change.label.length > 128) {
      throw new OrderStateCatalogError(
        422,
        "INVALID_STATE_CATALOG",
        "Custom state labels must be at most 128 characters"
      )
    }
    if ((change.after?.length ?? 0) > 64 || (change.replaces_code?.length ?? 0) > 64) {
      throw new OrderStateCatalogError(
        422,
        "INVALID_STATE_CATALOG",
        "State references must be at most 64 characters"
      )
    }
    if (RESERVED_CODES.has(change.code)) {
      throw new OrderStateCatalogError(
        422,
        "STATE_REPLACEMENT_NOT_ALLOWED",
        "CREATED, CANCELLED and FAILED cannot be replaced"
      )
    }
    if (labelsSeen.has(change.code) || definitions.some((row) => row.code === change.code)) {
      throw new OrderStateCatalogError(
        409,
        "STATE_KEY_CONFLICT",
        `State code ${change.code} already exists in the catalog`
      )
    }
    labelsSeen.add(change.code)

    if (change.action === "add") {
      if (!change.after) {
        throw new OrderStateCatalogError(
          422,
          "INVALID_STATE_CATALOG",
          "action=add requires after"
        )
      }
      const index = definitions.findIndex((row) => row.code === change.after)
      if (index < 0) {
        throw new OrderStateCatalogError(
          422,
          "INVALID_STATE_CATALOG",
          `after references an unknown state: ${change.after}`
        )
      }
      if (definitions[index].is_terminal) {
        throw new OrderStateCatalogError(
          422,
          "INVALID_STATE_CATALOG",
          "A custom state cannot be inserted after a terminal state"
        )
      }
      definitions.splice(index + 1, 0, makeDefinition(change, index + 2, false, null))
    } else if (change.action === "replace") {
      if (!change.replaces_code) {
        throw new OrderStateCatalogError(
          422,
          "INVALID_STATE_CATALOG",
          "action=replace requires replaces_code"
        )
      }
      const index = definitions.findIndex((row) => row.code === change.replaces_code)
      if (index < 0) {
        throw new OrderStateCatalogError(
          422,
          "INVALID_STATE_CATALOG",
          `replaces_code references an unknown state: ${change.replaces_code}`
        )
      }
      const target = definitions[index]
      if (target.kind !== "canonical" || RESERVED_CODES.has(target.code)) {
        throw new OrderStateCatalogError(
          422,
          "STATE_REPLACEMENT_NOT_ALLOWED",
          "Only canonical intermediate or DELIVERED states can be replaced"
        )
      }
      definitions.splice(
        index,
        1,
        makeDefinition(change, index + 1, target.code === "DELIVERED", target.code)
      )
    } else {
      throw new OrderStateCatalogError(
        422,
        "INVALID_STATE_CATALOG",
        "Unknown catalog action"
      )
    }
  }
  return definitions.map((definition, index) => ({
    ...definition,
    sort_order: index + 1,
  }))
}

/**
 * The code of the next state that a person adds, who only writes a name. A number is never used
 * twice, because the orders of an older version keep its states.
 */
export async function nextStateCode(client: PoolClient | Pool): Promise<string> {
  const result = await client.query(
    `SELECT COALESCE(MAX(substring(code FROM '^CUSTOM_([0-9]{1,9})$')::int), 0) + 1 AS next
       FROM order_state_definition`
  )
  return `CUSTOM_${result.rows[0].next}`
}

const versionConflict = () =>
  new OrderStateCatalogError(
    409,
    "STATE_CATALOG_VERSION_CONFLICT",
    "base_version is not the active catalog version"
  )

/** How the active version would be, without saving anything. */
export async function previewCatalog(
  client: PoolClient | Pool,
  baseVersion: number,
  changes: StateChange[]
): Promise<StateDefinition[]> {
  if ((await getActiveVersion(client)) !== baseVersion) throw versionConflict()
  const definitions = applyChanges(await loadDefinitions(client, baseVersion), changes)
  return definitions.map((definition, index) => toStateDefinition(definition, index + 1))
}

function checkRequest(request: CreateCatalogVersionRequest): void {
  if (!request.client_request_id || request.client_request_id.length > 128) {
    throw new OrderStateCatalogError(
      422,
      "INVALID_STATE_CATALOG",
      "client_request_id is required and must be at most 128 characters"
    )
  }
  if ((request.states?.length ?? 0) > 100) {
    throw new OrderStateCatalogError(
      422,
      "INVALID_STATE_CATALOG",
      "At most 100 custom state changes are allowed"
    )
  }
  if ((request.notes?.length ?? 0) > 1000) {
    throw new OrderStateCatalogError(
      422,
      "INVALID_STATE_CATALOG",
      "notes must be at most 1000 characters"
    )
  }
}

export async function createCatalogVersion(
  pool: Pool,
  request: CreateCatalogVersionRequest,
  createdBy: string
): Promise<{ catalog: OrderStateCatalog; created: boolean }> {
  checkRequest(request)
  return withTransaction(pool, async (client) => {
    const active = await lockActiveVersion(client)
    return (
      (await findRequest(client, request.client_request_id)) ??
      (await saveVersion(client, active, request, createdBy))
    )
  })
}

/** Null if another person has just saved a version. Whoever comes later waits here. */
export async function lockActiveVersion(client: PoolClient): Promise<number | null> {
  const result = await client.query(
    `SELECT version FROM order_state_catalog_version WHERE is_active FOR UPDATE`
  )
  return result.rows[0]?.version ?? null
}

/** The version of a request that was already saved. It is only certain with the lock. */
export async function findRequest(
  client: PoolClient,
  requestId: string
): Promise<{ catalog: OrderStateCatalog; created: false } | null> {
  const replay = await client.query(
    `SELECT * FROM order_state_catalog_version WHERE client_request_id = $1 LIMIT 1`,
    [requestId]
  )
  const version = replay.rows[0] as VersionRow | undefined
  return version ? { catalog: await catalogFromVersion(client, version), created: false } : null
}

/** Inside of a transaction with the lock of the active version. */
export async function saveVersion(
  client: PoolClient,
  active: number | null,
  request: CreateCatalogVersionRequest,
  createdBy: string
): Promise<{ catalog: OrderStateCatalog; created: true }> {
  if (!active || active !== request.base_version) throw versionConflict()
  const baseDefinitions = await loadDefinitions(client, active)
  const definitions = applyChanges(baseDefinitions, request.states ?? [])
  if (!definitions.some((row) => row.code === "CREATED")) {
    throw new OrderStateCatalogError(
      422,
      "INVALID_STATE_CATALOG",
      "The new catalog must include CREATED"
    )
  }
  const stateDefinitions = definitions.map((definition, index) =>
    toStateDefinition(definition, index + 1)
  )
  const transitions = buildEdges(stateDefinitions)
  const nextResult = await client.query(
    `SELECT COALESCE(MAX(version), 0) + 1 AS next FROM order_state_catalog_version`
  )
  const version = Number(nextResult.rows[0].next)

  await client.query(`UPDATE order_state_catalog_version SET is_active = false WHERE is_active`)
  await client.query(
    `INSERT INTO order_state_catalog_version
       (version, base_version, is_active, source, client_request_id, created_by, notes)
     VALUES ($1, $2, true, 'custom', $3, $4, $5)`,
    [version, active, request.client_request_id, createdBy, request.notes ?? null]
  )
  for (const definition of definitions) {
    await client.query(
      `INSERT INTO order_state_definition
         (catalog_version, code, label_key, label, kind, is_terminal, sort_order, replaces_code)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
      [
        version,
        definition.code,
        definition.label_key,
        definition.label,
        definition.kind,
        definition.is_terminal,
        definition.sort_order,
        definition.replaces_code,
      ]
    )
  }
  for (const edge of transitions) {
    await client.query(
      `INSERT INTO order_state_transition (catalog_version, from_code, to_code)
       VALUES ($1, $2, $3)`,
      [version, edge.from, edge.to]
    )
  }
  return { catalog: await catalogFromVersion(client, await findVersion(client, version)), created: true }
}
