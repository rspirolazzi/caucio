import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/**
 * Gives the Medusa Order module the fields required by the normalized order
 * ingestion pipeline. Order items and Medusa's own order module remain the
 * source of truth for the commercial order; these columns add the channel
 * identity, canonical/raw status and mapping diagnostics.
 */
export class Migration20260101000001 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      ALTER TABLE "order"
        ADD COLUMN IF NOT EXISTS "external_order_id" varchar(255),
        ADD COLUMN IF NOT EXISTS "external_total" numeric(14,2),
        ADD COLUMN IF NOT EXISTS "external_currency" char(3),
        ADD COLUMN IF NOT EXISTS "external_customer" jsonb,
        ADD COLUMN IF NOT EXISTS "external_created_at" timestamptz,
        ADD COLUMN IF NOT EXISTS "external_updated_at" timestamptz,
        ADD COLUMN IF NOT EXISTS "status_mapping_missing" boolean NOT NULL DEFAULT false,
        ADD COLUMN IF NOT EXISTS "last_event_id" varchar(255);
    `)
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_order_channel_external_order_id"
        ON "order" ("channel", "external_order_id")
        WHERE "external_order_id" IS NOT NULL;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "order_ingestion_alert" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "order_id" varchar(255) NOT NULL,
        "channel" varchar(64) NOT NULL,
        "external_order_id" varchar(255) NOT NULL,
        "event_id" varchar(255) NOT NULL,
        "raw_status" varchar(128) NOT NULL,
        "canonical_status" varchar(64) NOT NULL,
        "detected_at" timestamptz NOT NULL DEFAULT now(),
        "resolved_at" timestamptz,
        UNIQUE ("order_id", "event_id", "raw_status")
      );
    `)
  }

  async down(): Promise<void> {
    this.addSql(`DROP TABLE IF EXISTS "order_ingestion_alert";`)
    this.addSql(`DROP INDEX IF EXISTS "uq_order_channel_external_order_id";`)
    this.addSql(`
      ALTER TABLE "order"
        DROP COLUMN IF EXISTS "external_order_id",
        DROP COLUMN IF EXISTS "external_total",
        DROP COLUMN IF EXISTS "external_currency",
        DROP COLUMN IF EXISTS "external_customer",
        DROP COLUMN IF EXISTS "external_created_at",
        DROP COLUMN IF EXISTS "external_updated_at",
        DROP COLUMN IF EXISTS "status_mapping_missing",
        DROP COLUMN IF EXISTS "last_event_id";
    `)
  }
}
