import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/**
 * Base migration for every tenant Medusa instance.
 *
 * Canonical order states are stored in English. Visible labels live in the
 * i18n dictionaries. A tenant can add custom states in a later tenant-specific
 * migration without touching the platform control plane.
 */
export class Migration20260101000000 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "order_status" (
        "code" varchar(64) PRIMARY KEY,
        "label_key" varchar(128) NOT NULL,
        "is_terminal" boolean NOT NULL DEFAULT false,
        "sort_order" integer NOT NULL
      );
    `)
    this.addSql(`
      INSERT INTO "order_status" ("code", "label_key", "is_terminal", "sort_order")
      VALUES
        ('CREATED', 'order.status.created', false, 1),
        ('IN_PREPARATION', 'order.status.in_preparation', false, 2),
        ('READY', 'order.status.ready', false, 3),
        ('IN_TRANSIT', 'order.status.in_transit', false, 4),
        ('DELIVERED', 'order.status.delivered', true, 5),
        ('CANCELLED', 'order.status.cancelled', true, 6),
        ('FAILED', 'order.status.failed', true, 7)
      ON CONFLICT ("code") DO NOTHING;
    `)
    this.addSql(`
      ALTER TABLE "order"
        ADD COLUMN IF NOT EXISTS "canonical_status" varchar(64) NOT NULL DEFAULT 'CREATED',
        ADD COLUMN IF NOT EXISTS "raw_status" varchar(128),
        ADD COLUMN IF NOT EXISTS "channel" varchar(64);
    `)
    this.addSql(`
      ALTER TABLE "user"
        ADD COLUMN IF NOT EXISTS "panel_role" varchar(16),
        ADD COLUMN IF NOT EXISTS "must_change_password" boolean NOT NULL DEFAULT false;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "panel_user" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "email" varchar(255) NOT NULL UNIQUE,
        "role" varchar(16) NOT NULL CHECK ("role" IN ('admin', 'write', 'read')),
        "password_hash" text NOT NULL,
        "must_change_password" boolean NOT NULL DEFAULT true,
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
  }

  async down(): Promise<void> {
    this.addSql(`DROP TABLE IF EXISTS "panel_user";`)
    this.addSql(`
      ALTER TABLE "user"
        DROP COLUMN IF EXISTS "panel_role",
        DROP COLUMN IF EXISTS "must_change_password";
    `)
    this.addSql(`
      ALTER TABLE "order"
        DROP COLUMN IF EXISTS "canonical_status",
        DROP COLUMN IF EXISTS "raw_status",
        DROP COLUMN IF EXISTS "channel";
    `)
    this.addSql(`DROP TABLE IF EXISTS "order_status";`)
  }
}
