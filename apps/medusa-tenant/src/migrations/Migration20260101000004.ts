import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/** Access switch of the tenant. The reason of a suspension is never stored here. */
export class Migration20260101000004 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "tenant_access" (
        "id" boolean PRIMARY KEY DEFAULT true CHECK ("id"),
        "suspended" boolean NOT NULL DEFAULT false,
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
    this.addSql(`INSERT INTO "tenant_access" ("id") VALUES (true) ON CONFLICT ("id") DO NOTHING;`)
  }

  async down(): Promise<void> {
    this.addSql(`DROP TABLE IF EXISTS "tenant_access";`)
  }
}
