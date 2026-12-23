import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"
import { Pool } from "pg"
import { authorizeInternal } from "../../../../lib/internal-auth"
import { buildDatabaseUrl } from "../../../../lib/db"
import { listVersions } from "../../../../services/order-state-catalog"
import { OrderStateCatalogError } from "../../../../services/order-state-types"

const pool = new Pool({ connectionString: buildDatabaseUrl() })

export async function GET(req: MedusaRequest, res: MedusaResponse): Promise<void> {
  if (!authorizeInternal(req, res)) return
  try {
    res.status(200).json(await listVersions(pool))
  } catch (error) {
    if (error instanceof OrderStateCatalogError) {
      res.status(error.status).json({ code: error.code, message: error.message })
      return
    }
    res.status(500).json({
      code: "ORDER_STATE_CATALOG_FAILED",
      message: "The order state catalog versions could not be read",
    })
  }
}
