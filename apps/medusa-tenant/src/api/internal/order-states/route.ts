import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { authorizeInternal } from "../../../lib/internal-auth"
import { buildDatabaseUrl } from "../../../lib/db"
import {
  createCatalogVersion,
  getCatalog,
} from "../../../services/order-state-catalog"
import {
  OrderStateCatalogError,
  type CreateCatalogVersionRequest,
} from "../../../services/order-state-types"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

function fail(res: MedusaResponse, error: unknown): void {
  if (error instanceof OrderStateCatalogError) {
    res.status(error.status).json({ code: error.code, message: error.message })
    return
  }
  res.status(500).json({
    code: "ORDER_STATE_CATALOG_FAILED",
    message: "The order state catalog could not be read or updated",
  })
}

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const rawVersion = (req.query as { version?: string | string[] }).version
  const versionValue = Array.isArray(rawVersion) ? rawVersion[0] : rawVersion
  const version = versionValue ? Number(versionValue) : undefined
  if (versionValue && (!Number.isInteger(version) || (version ?? 0) < 1)) {
    res.status(422).json({ code: "INVALID_STATE_CATALOG", message: "version must be a positive integer" })
    return
  }
  try {
    res.status(200).json(await getCatalog(pool, version))
  } catch (error) {
    fail(res, error)
  }
}

export async function POST(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  const body = (req.body ?? {}) as Partial<CreateCatalogVersionRequest>
  if (
    !body.client_request_id ||
    !body.base_version ||
    !Array.isArray(body.states)
  ) {
    res.status(422).json({
      code: "INVALID_STATE_CATALOG",
      message: "client_request_id, base_version and states are required",
    })
    return
  }
  try {
    const result = await createCatalogVersion(
      pool,
      {
        client_request_id: body.client_request_id,
        base_version: Number(body.base_version),
        states: body.states,
        notes: body.notes ?? null,
      },
      "platform"
    )
    console.log(
      JSON.stringify({
        event: "order_state_catalog_created",
        version: result.catalog.version,
        base_version: result.catalog.base_version,
        created: result.created,
      })
    )
    res.status(result.created ? 201 : 200).json(result.catalog)
  } catch (error) {
    fail(res, error)
  }
}
