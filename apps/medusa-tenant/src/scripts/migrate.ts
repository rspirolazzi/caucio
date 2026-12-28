import { Migrator } from "@medusajs/framework/mikro-orm/migrations"
import { MikroORM } from "@medusajs/framework/mikro-orm/postgresql"
import { join } from "node:path"
import { buildDatabaseUrl, databaseDriverOptions } from "../lib/db"

/**
 * `medusa db:migrate` only runs the migrations of the modules. These extend tables of
 * several modules, so they run here, after it, and are recorded in their own table.
 */
async function main(): Promise<void> {
  const path = join(__dirname, "..", "migrations")
  const orm = await MikroORM.init({
    clientUrl: buildDatabaseUrl(),
    driverOptions: databaseDriverOptions(),
    entities: [],
    discovery: { warnWhenNoEntities: false },
    extensions: [Migrator],
    migrations: { path, pathTs: path, tableName: "tenant_migrations", snapshot: false },
  })
  try {
    const applied = await orm.getMigrator().up()
    console.log(
      JSON.stringify({ event: "tenant_migrations_applied", names: applied.map(({ name }) => name) })
    )
  } finally {
    await orm.close()
  }
}

main().catch((error: unknown) => {
  console.error(error)
  process.exitCode = 1
})
