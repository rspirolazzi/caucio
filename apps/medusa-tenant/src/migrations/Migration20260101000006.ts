import { Migration } from "@medusajs/framework/mikro-orm/migrations"

/** Sessions and activity of the merchant application, and what its lists need. */
export class Migration20260101000006 extends Migration {
  async up(): Promise<void> {
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "panel_session" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "panel_user_id" uuid NOT NULL REFERENCES "panel_user" ("id") ON DELETE CASCADE,
        "token_hash" char(64) NOT NULL UNIQUE,
        "client" varchar(16) NOT NULL CHECK ("client" IN ('web', 'android')),
        "created_at" timestamptz NOT NULL DEFAULT now(),
        "last_used_at" timestamptz NOT NULL DEFAULT now(),
        "expires_at" timestamptz NOT NULL DEFAULT now() + interval '30 days',
        "revoked_at" timestamptz
      );
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_panel_session_user" ON "panel_session" ("panel_user_id");
    `)
    // Without a foreign key to the actor, so that the record does not depend on the user.
    this.addSql(`
      CREATE TABLE IF NOT EXISTS "panel_activity" (
        "id" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        "occurred_at" timestamptz NOT NULL DEFAULT now(),
        "actor_id" uuid NOT NULL,
        "action" varchar(64) NOT NULL,
        "target" varchar(128),
        "result" varchar(16) NOT NULL CHECK ("result" IN ('succeeded', 'rejected', 'failed')),
        "error_code" varchar(64),
        "correlation_id" varchar(64) NOT NULL
      );
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_panel_activity_recent"
        ON "panel_activity" ("occurred_at" DESC);
    `)
    this.addSql(`
      CREATE OR REPLACE FUNCTION panel_activity_append_only() RETURNS trigger
      LANGUAGE plpgsql AS $$
      BEGIN
        IF TG_OP = 'DELETE' AND OLD.occurred_at < now() - interval '365 days' THEN
          RETURN OLD;
        END IF;
        RAISE EXCEPTION 'panel_activity only accepts new rows';
      END;
      $$;
    `)
    this.addSql(`
      CREATE OR REPLACE TRIGGER "tr_panel_activity_append_only"
        BEFORE UPDATE OR DELETE ON "panel_activity"
        FOR EACH ROW EXECUTE FUNCTION panel_activity_append_only();
    `)
    this.addSql(`
      ALTER TABLE "panel_user"
        ADD COLUMN IF NOT EXISTS "failed_attempts" integer NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS "locked_until" timestamptz;
    `)
    this.addSql(`
      ALTER TABLE "panel_user_notification_preference"
        ADD COLUMN IF NOT EXISTS "sound_enabled" boolean NOT NULL DEFAULT false;
    `)
    this.addSql(`
      ALTER TABLE "notification_delivery" ADD COLUMN IF NOT EXISTS "read_at" timestamptz;
    `)
    this.addSql(`
      ALTER TABLE "order"
        ADD COLUMN IF NOT EXISTS "channel_status" varchar(64),
        ADD COLUMN IF NOT EXISTS "channel_moved_after_close" boolean NOT NULL DEFAULT false;
    `)
    // They waited for the inbox of Novu. The merchant application reads them from here.
    this.addSql(`
      UPDATE "notification_delivery"
         SET "status" = 'delivered', "next_attempt_at" = NULL, "lease_until" = NULL,
             "updated_at" = now()
       WHERE "recipient_type" = 'merchant' AND "channel" = 'in_app' AND "status" = 'pending';
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_order_recent" ON "order" ("created_at" DESC, "id" DESC);
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_order_status_recent"
        ON "order" ("canonical_status", "created_at" DESC);
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_order_consumer" ON "order" ("notification_consumer_id");
    `)
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_notification_delivery_notice"
        ON "notification_delivery" ("recipient_id", "created_at" DESC, "id" DESC)
        WHERE "recipient_type" = 'merchant' AND "channel" = 'in_app';
    `)
    // The application counts them every few seconds.
    this.addSql(`
      CREATE INDEX IF NOT EXISTS "ix_notification_delivery_unread"
        ON "notification_delivery" ("recipient_id")
        WHERE "recipient_type" = 'merchant' AND "channel" = 'in_app' AND "status" = 'delivered'
          AND "read_at" IS NULL;
    `)
  }

  async down(): Promise<void> {
    this.addSql(`DROP INDEX IF EXISTS "ix_notification_delivery_unread";`)
    this.addSql(`DROP INDEX IF EXISTS "ix_notification_delivery_notice";`)
    this.addSql(`DROP INDEX IF EXISTS "ix_order_consumer";`)
    this.addSql(`DROP INDEX IF EXISTS "ix_order_status_recent";`)
    this.addSql(`DROP INDEX IF EXISTS "ix_order_recent";`)
    this.addSql(`
      ALTER TABLE "order"
        DROP COLUMN IF EXISTS "channel_moved_after_close",
        DROP COLUMN IF EXISTS "channel_status";
    `)
    this.addSql(`ALTER TABLE "notification_delivery" DROP COLUMN IF EXISTS "read_at";`)
    this.addSql(`
      ALTER TABLE "panel_user_notification_preference" DROP COLUMN IF EXISTS "sound_enabled";
    `)
    this.addSql(`
      ALTER TABLE "panel_user"
        DROP COLUMN IF EXISTS "locked_until",
        DROP COLUMN IF EXISTS "failed_attempts";
    `)
    this.addSql(`DROP TABLE IF EXISTS "panel_activity";`)
    this.addSql(`DROP FUNCTION IF EXISTS panel_activity_append_only();`)
    this.addSql(`DROP TABLE IF EXISTS "panel_session";`)
  }
}
