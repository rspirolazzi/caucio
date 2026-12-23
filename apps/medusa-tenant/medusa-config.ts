import { defineConfig } from "@medusajs/framework/utils"
import { buildDatabaseUrl } from "./src/lib/db"

const databaseUrl = buildDatabaseUrl()

// The tenant PostgreSQL of the platform is on the private Docker network and
// does not terminate TLS. Medusa defaults to TLS for any host that is not
// localhost, so the local/production internal database must opt out explicitly.
const databaseDriverOptions =
  process.env.DATABASE_SSL === "false"
    ? { connection: { ssl: false } }
    : process.env.DATABASE_SSL === "true"
      ? { connection: { ssl: { rejectUnauthorized: false } } }
      : undefined

export default defineConfig({
  projectConfig: {
    databaseUrl,
    databaseDriverOptions,
    redisUrl: process.env.REDIS_URL,
    http: {
      jwtSecret: process.env.JWT_SECRET,
      cookieSecret: process.env.COOKIE_SECRET,
      storeCors: process.env.STORE_CORS ?? "*",
      adminCors: process.env.ADMIN_CORS ?? "*",
      authCors: process.env.AUTH_CORS ?? "*",
    },
  },
  admin: {
    backendUrl: process.env.MEDUSA_BACKEND_URL,
  },
})
