import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/**
 * Versioned order state catalog, transitions and append-only history.
 *
 * Version 1 is the canonical flow. Later versions are data migrations created
 * at provisioning or from the admin API; they never modify version 1.
 */
export class Migration20260101000002 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "order_state_catalog_version" (
        "version" integer PRIMARY KEY,
        "base_version" integer,
        "is_active" boolean NOT NULL DEFAULT false,
        "source" varchar(16) NOT NULL CHECK ("source" IN ('base', 'custom')),
        "client_request_id" varchar(128) UNIQUE,
        "created_by" varchar(255),
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "notes" text
      );
    `)
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_order_state_catalog_version_active"
        ON "order_state_catalog_version" ("is_active") WHERE "is_active";
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "order_state_definition" (
        "catalog_version" integer NOT NULL REFERENCES "order_state_catalog_version" ("version"),
        "code" varchar(64) NOT NULL,
        "label_key" varchar(128),
        "label" varchar(128),
        "kind" varchar(16) NOT NULL CHECK ("kind" IN ('canonical', 'custom')),
        "is_terminal" boolean NOT NULL DEFAULT false,
        "sort_order" integer NOT NULL,
        "replaces_code" varchar(64),
        PRIMARY KEY ("catalog_version", "code"),
        CHECK (
          ("kind" = 'canonical' AND "label_key" IS NOT NULL)
          OR ("kind" = 'custom' AND "label" IS NOT NULL)
        )
      );
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "order_state_transition" (
        "catalog_version" integer NOT NULL REFERENCES "order_state_catalog_version" ("version"),
        "from_code" varchar(64) NOT NULL,
        "to_code" varchar(64) NOT NULL,
        PRIMARY KEY ("catalog_version", "from_code", "to_code")
      );
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "order_status_history" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "order_id" text NOT NULL,
        "from_status" varchar(64),
        "to_status" varchar(64) NOT NULL,
        "changed_by" varchar(255) NOT NULL,
        "changed_by_type" varchar(16) NOT NULL CHECK ("changed_by_type" IN ('system', 'user')),
        "channel" varchar(64) NOT NULL,
        "event_id" varchar(255),
        "idempotency_key" varchar(255),
        "catalog_version" integer NOT NULL,
        "reason" text,
        "metadata" jsonb,
        "occurred_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_order_status_history_event"
        ON "order_status_history" ("order_id", "event_id", "to_status")
        WHERE "event_id" IS NOT NULL;
    `)
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_order_status_history_idempotency"
        ON "order_status_history" ("order_id", "idempotency_key")
        WHERE "idempotency_key" IS NOT NULL;
    `)
    this.addSql(`
      ALTER TABLE "order"
        ADD COLUMN IF NOT EXISTS "state_catalog_version" integer NOT NULL DEFAULT 1,
        ADD COLUMN IF NOT EXISTS "mapping_version" varchar(64);
    `)
    this.addSql(`
      INSERT INTO "order_state_catalog_version"
        ("version", "base_version", "is_active", "source", "created_by", "notes")
      VALUES (1, NULL, true, 'base', 'system', 'Canonical base catalog')
      ON CONFLICT ("version") DO NOTHING;
    `)
    this.addSql(`
      INSERT INTO "order_state_definition"
        ("catalog_version", "code", "label_key", "label", "kind", "is_terminal", "sort_order", "replaces_code")
      SELECT
        1,
        "code",
        "label_key",
        NULL,
        'canonical',
        "is_terminal",
        "sort_order",
        NULL
      FROM "order_status"
      ON CONFLICT ("catalog_version", "code") DO NOTHING;
    `)
    this.addSql(`
      INSERT INTO "order_state_transition" ("catalog_version", "from_code", "to_code")
      VALUES
        (1, 'CREATED', 'IN_PREPARATION'),
        (1, 'IN_PREPARATION', 'READY'),
        (1, 'READY', 'IN_TRANSIT'),
        (1, 'IN_TRANSIT', 'DELIVERED'),
        (1, 'CREATED', 'CANCELLED'),
        (1, 'IN_PREPARATION', 'CANCELLED'),
        (1, 'READY', 'CANCELLED'),
        (1, 'IN_TRANSIT', 'CANCELLED'),
        (1, 'CREATED', 'FAILED'),
        (1, 'IN_PREPARATION', 'FAILED'),
        (1, 'READY', 'FAILED'),
        (1, 'IN_TRANSIT', 'FAILED')
      ON CONFLICT ("catalog_version", "from_code", "to_code") DO NOTHING;
    `)
    this.addSql(`
      INSERT INTO "order_status_history"
        ("order_id", "from_status", "to_status", "changed_by", "changed_by_type",
         "channel", "catalog_version", "reason", "occurred_at")
      SELECT
        o."id",
        NULL,
        o."canonical_status",
        'system',
        'system',
        COALESCE(o."channel", 'legacy'),
        1,
        'backfill',
        COALESCE(o."external_updated_at", o."updated_at", now())
      FROM "order" o
      WHERE NOT EXISTS (
        SELECT 1 FROM "order_status_history" h
        WHERE h."order_id" = o."id"
          AND h."event_id" IS NULL
          AND h."idempotency_key" IS NULL
          AND h."reason" = 'backfill'
      );
    `)
    this.addSql(`
      CREATE OR REPLACE FUNCTION prevent_order_status_history_mutation()
      RETURNS trigger AS $$
      BEGIN
        RAISE EXCEPTION 'order_status_history is append-only';
      END;
      $$ LANGUAGE plpgsql;
    `)
    this.addSql(`
      DROP TRIGGER IF EXISTS "trg_order_status_history_immutable" ON "order_status_history";
    `)
    this.addSql(`
      CREATE TRIGGER "trg_order_status_history_immutable"
      BEFORE UPDATE OR DELETE ON "order_status_history"
      FOR EACH ROW EXECUTE FUNCTION prevent_order_status_history_mutation();
    `)
  }

  async down(): Promise<void> {
    this.addSql(`DROP TRIGGER IF EXISTS "trg_order_status_history_immutable" ON "order_status_history";`)
    this.addSql(`DROP FUNCTION IF EXISTS prevent_order_status_history_mutation();`)
    this.addSql(`DROP TABLE IF EXISTS "order_status_history";`)
    this.addSql(`DROP TABLE IF EXISTS "order_state_transition";`)
    this.addSql(`DROP TABLE IF EXISTS "order_state_definition";`)
    this.addSql(`DROP TABLE IF EXISTS "order_state_catalog_version";`)
    this.addSql(`
      ALTER TABLE "order"
        DROP COLUMN IF EXISTS "state_catalog_version",
        DROP COLUMN IF EXISTS "mapping_version";
    `)
  }
}
