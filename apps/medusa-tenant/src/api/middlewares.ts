import { defineMiddlewares } from "@medusajs/framework/http"
import { pool } from "../lib/pool"
import { tenantAccessGate } from "../lib/tenant-access"

export default defineMiddlewares({
  routes: [{ matcher: "/*", middlewares: [tenantAccessGate(pool)] }],
})
