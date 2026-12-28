import { defineMiddlewares } from "@medusajs/framework/http"
import { Pool } from "pg"
import { buildDatabaseUrl } from "../lib/db"
import { tenantAccessGate } from "../lib/tenant-access"

// Without a limit, requests would wait forever while the database is down.
const pool = new Pool({ connectionString: buildDatabaseUrl(), connectionTimeoutMillis: 5000 })

export default defineMiddlewares({
  routes: [{ matcher: "/*", middlewares: [tenantAccessGate(pool)] }],
})
