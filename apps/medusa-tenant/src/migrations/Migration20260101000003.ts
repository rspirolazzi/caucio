import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/**
 * Notification outbox, deliveries, consumers, preferences and tracking links.
 *
 * Existing history does not produce events, so old orders are never notified.
 * Credentials are held by Novu; no column here stores a secret.
 */
export class Migration20260101000003 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "notification_event" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "type" varchar(32) NOT NULL CHECK ("type" IN (
          'order.created', 'order.status_changed', 'order.cancelled',
          'ingestion.failed', 'channel.test'
        )),
        "dedupe_key" varchar(255) NOT NULL UNIQUE,
        "order_id" text,
        "from_status" varchar(64),
        "to_status" varchar(64),
        "catalog_version" integer,
        "payload" jsonb NOT NULL DEFAULT '{}'::jsonb,
        "occurred_at" timestamptz NOT NULL DEFAULT now(),
        "processed_at" timestamptz,
        CHECK (("order_id" IS NOT NULL) = ("type" LIKE 'order.%'))
      );
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_notification_event_unprocessed"
        ON "notification_event" ("occurred_at") WHERE "processed_at" IS NULL;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "notification_delivery" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "event_id" uuid NOT NULL REFERENCES "notification_event" ("id") ON DELETE CASCADE,
        "recipient_type" varchar(16) NOT NULL CHECK ("recipient_type" IN ('consumer', 'merchant')),
        "recipient_id" varchar(64) NOT NULL,
        "channel" varchar(16) NOT NULL
          CHECK ("channel" IN ('in_app', 'email', 'sms', 'telegram', 'none')),
        "status" varchar(16) NOT NULL DEFAULT 'pending' CHECK ("status" IN (
          'pending', 'sent', 'delivered', 'failed', 'expired', 'suspended',
          'disabled', 'unavailable'
        )),
        "attempts" integer NOT NULL DEFAULT 0 CHECK ("attempts" BETWEEN 0 AND 6),
        "attempt_started_at" timestamptz,
        "next_attempt_at" timestamptz,
        "lease_until" timestamptz,
        "expires_at" timestamptz NOT NULL,
        "destination_masked" varchar(128),
        "reason" varchar(64),
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "updated_at" timestamptz NOT NULL DEFAULT now(),
        CHECK (("channel" = 'none') = ("status" IN ('disabled', 'unavailable')))
      );
    `)
    this.addSql(`
      CREATE UNIQUE INDEX IF NOT EXISTS "uq_notification_delivery_target"
        ON "notification_delivery" ("event_id", "recipient_type", "recipient_id", "channel");
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_notification_delivery_due"
        ON "notification_delivery" ("next_attempt_at") WHERE "status" IN ('pending', 'sent');
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_notification_delivery_recent"
        ON "notification_delivery" ("created_at" DESC, "id" DESC);
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "notification_consumer" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "identity_key" char(64) NOT NULL UNIQUE,
        "email" varchar(255),
        "phone" varchar(20),
        "telegram_linked_at" timestamptz,
        "telegram_link_requested_at" timestamptz,
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
    this.addSql(`
      ALTER TABLE "order"
        ADD COLUMN IF NOT EXISTS "notification_consumer_id" uuid
          REFERENCES "notification_consumer" ("id") ON DELETE SET NULL;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "notification_consumer_preference" (
        "consumer_id" uuid NOT NULL REFERENCES "notification_consumer" ("id") ON DELETE CASCADE,
        "event_type" varchar(32) NOT NULL
          CHECK ("event_type" IN ('order.created', 'order.status_changed', 'order.cancelled')),
        "channels" text[] NOT NULL
          CHECK ("channels" <@ ARRAY['in_app', 'email', 'sms', 'telegram']::text[]),
        "updated_at" timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY ("consumer_id", "event_type")
      );
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "notification_channel" (
        "channel" varchar(16) PRIMARY KEY
          CHECK ("channel" IN ('in_app', 'email', 'sms', 'telegram')),
        "is_configured" boolean NOT NULL DEFAULT false,
        "is_enabled" boolean NOT NULL DEFAULT false,
        "config_public" jsonb NOT NULL DEFAULT '{}'::jsonb,
        "updated_by" varchar(255),
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
    this.addSql(`
      INSERT INTO "notification_channel" ("channel", "is_configured", "is_enabled", "updated_by")
      VALUES ('in_app', true, true, 'system')
      ON CONFLICT ("channel") DO NOTHING;
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "panel_user_notification_preference" (
        "panel_user_id" uuid PRIMARY KEY REFERENCES "panel_user" ("id") ON DELETE CASCADE,
        "email_enabled" boolean NOT NULL DEFAULT false,
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "tracking_link" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "order_id" text NOT NULL UNIQUE,
        "consumer_id" uuid NOT NULL REFERENCES "notification_consumer" ("id") ON DELETE CASCADE,
        "version" integer NOT NULL DEFAULT 1 CHECK ("version" >= 1),
        "revoked_at" timestamptz,
        "expires_at" timestamptz,
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "updated_at" timestamptz NOT NULL DEFAULT now()
      );
    `)
  }

  async down(): Promise<void> {
    this.addSql(`DROP TABLE IF EXISTS "tracking_link";`)
    this.addSql(`DROP TABLE IF EXISTS "panel_user_notification_preference";`)
    this.addSql(`DROP TABLE IF EXISTS "notification_channel";`)
    this.addSql(`DROP TABLE IF EXISTS "notification_consumer_preference";`)
    this.addSql(`ALTER TABLE "order" DROP COLUMN IF EXISTS "notification_consumer_id";`)
    this.addSql(`DROP TABLE IF EXISTS "notification_consumer";`)
    this.addSql(`DROP TABLE IF EXISTS "notification_delivery";`)
    this.addSql(`DROP TABLE IF EXISTS "notification_event";`)
  }
}
