import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/** Real channels: what they say about the delivery, and what the merchant answers to them. */
export class Migration20260101000007 extends Migration {
  async up(): Promise<void> {
    // Null in the orders of the test format, which never create actions.
    this.addSql(`
      ALTER TABLE "order"
        ADD COLUMN IF NOT EXISTS "channel_contract" varchar(32),
        ADD COLUMN IF NOT EXISTS "respond_by" timestamptz,
        ADD COLUMN IF NOT EXISTS "fulfilment" jsonb;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "channel_action" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "order_id" text NOT NULL REFERENCES "order" ("id") ON DELETE CASCADE,
        "kind" varchar(16) NOT NULL
          CHECK ("kind" IN ('accept', 'reject', 'cancel', 'ready', 'dispatched')),
        "status" varchar(16) NOT NULL DEFAULT 'pending'
          CHECK ("status" IN ('pending', 'sending', 'confirmed', 'refused', 'failed', 'obsolete')),
        "requested_by" varchar(255) NOT NULL,
        "requested_by_type" varchar(32) NOT NULL,
        "idempotency_key" varchar(128) NOT NULL,
        "minutes" integer CHECK ("minutes" > 0),
        "reason" varchar(64),
        "item_ids" jsonb,
        "notified" boolean NOT NULL DEFAULT false,
        "attempts" integer NOT NULL DEFAULT 0 CHECK ("attempts" >= 0),
        "next_attempt_at" timestamptz,
        "locked_until" timestamptz,
        "expires_at" timestamptz,
        "error_code" varchar(64),
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "finished_at" timestamptz,
        UNIQUE ("order_id", "idempotency_key")
      );
    `)
    // Two persons can decide at the same time: only the first one reaches the channel.
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_channel_action_decision"
        ON "channel_action" ("order_id")
        WHERE "kind" IN ('accept', 'reject', 'cancel') AND "status" IN ('pending', 'sending');
    `)
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_channel_action_notice"
        ON "channel_action" ("order_id", "kind")
        WHERE "kind" IN ('ready', 'dispatched');
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_channel_action_due"
        ON "channel_action" ("next_attempt_at")
        WHERE "status" IN ('pending', 'sending');
    `)
    // Events that arrived before their order.
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "channel_early_event" (
        "channel" varchar(32) NOT NULL,
        "external_order_id" varchar(255) NOT NULL,
        "event_id" varchar(255) NOT NULL,
        "payload" jsonb NOT NULL,
        "received_at" timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY ("channel", "external_order_id", "event_id")
      );
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_channel_early_event_received"
        ON "channel_early_event" ("received_at");
    `)
    this.addSql(`
      ALTER TABLE "notification_event"
        DROP CONSTRAINT IF EXISTS "notification_event_type_check",
        DROP CONSTRAINT IF EXISTS "notification_event_check",
        ADD CONSTRAINT "notification_event_type_check" CHECK ("type" IN (
          'order.created', 'order.status_changed', 'order.cancelled', 'order.expiring',
          'order.modified', 'channel.action_failed', 'channel.credentials_rejected',
          'ingestion.failed', 'channel.test'
        )),
        ADD CONSTRAINT "notification_event_check" CHECK (
          ("order_id" IS NOT NULL) = ("type" LIKE 'order.%' OR "type" = 'channel.action_failed')
        );
    `)
  }

  async down(): Promise<void> {
    this.addSql(`
      DELETE FROM "notification_event" WHERE "type" IN (
        'order.expiring', 'order.modified', 'channel.action_failed', 'channel.credentials_rejected'
      );
    `)
    this.addSql(`
      ALTER TABLE "notification_event"
        DROP CONSTRAINT IF EXISTS "notification_event_type_check",
        DROP CONSTRAINT IF EXISTS "notification_event_check",
        ADD CONSTRAINT "notification_event_type_check" CHECK ("type" IN (
          'order.created', 'order.status_changed', 'order.cancelled',
          'ingestion.failed', 'channel.test'
        )),
        ADD CONSTRAINT "notification_event_check" CHECK (
          ("order_id" IS NOT NULL) = ("type" LIKE 'order.%')
        );
    `)
    this.addSql(`DROP TABLE IF EXISTS "channel_early_event";`)
    this.addSql(`DROP TABLE IF EXISTS "channel_action";`)
    this.addSql(`
      ALTER TABLE "order"
        DROP COLUMN IF EXISTS "fulfilment",
        DROP COLUMN IF EXISTS "respond_by",
        DROP COLUMN IF EXISTS "channel_contract";
    `)
  }
}
