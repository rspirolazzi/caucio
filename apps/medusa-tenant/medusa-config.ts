import { defineConfig } from "@medusajs/framework/utils"
import { buildDatabaseUrl, databaseDriverOptions } from "./src/lib/db"

export default defineConfig({
  projectConfig: {
    databaseUrl: buildDatabaseUrl(),
    databaseDriverOptions: databaseDriverOptions(),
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
