import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/** Access of the panel users, managed by the operator, and the visible name of the merchant. */
export class Migration20260101000005 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      ALTER TABLE "panel_user"
        ADD COLUMN IF NOT EXISTS "password_expires_at" timestamptz NULL,
        ADD COLUMN IF NOT EXISTS "revoked_at" timestamptz NULL;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "merchant_profile" (
        "id" boolean PRIMARY KEY DEFAULT true CHECK ("id"),
        "name" varchar(255) NULL,
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
    this.addSql(`INSERT INTO "merchant_profile" ("id") VALUES (true) ON CONFLICT ("id") DO NOTHING;`)
  }

  async down(): Promise<void> {
    this.addSql(`DROP TABLE IF EXISTS "merchant_profile";`)
    this.addSql(`
      ALTER TABLE "panel_user"
        DROP COLUMN IF EXISTS "revoked_at",
        DROP COLUMN IF EXISTS "password_expires_at";
    `)
  }
}
