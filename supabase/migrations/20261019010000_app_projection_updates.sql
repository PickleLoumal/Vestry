-- Unify application invalidation on one commit-scoped channel.
CREATE OR REPLACE FUNCTION memory.publish_automation_projection_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = memory, pg_temp
AS $$
DECLARE
    projection_user_id TEXT;
    projection_automation_id UUID;
    projection_updated_at TIMESTAMPTZ;
    changed_row RECORD;
BEGIN
    IF TG_OP = 'DELETE' THEN
        changed_row := OLD;
    ELSE
        changed_row := NEW;
    END IF;

    IF TG_TABLE_NAME = 'automations' THEN
        projection_user_id := changed_row.user_id;
        projection_automation_id := changed_row.id;
        projection_updated_at := COALESCE(changed_row.updated_at, NOW());
    ELSIF TG_TABLE_NAME = 'automation_runs' THEN
        projection_user_id := changed_row.user_id;
        projection_automation_id := changed_row.automation_id;
        projection_updated_at := COALESCE(changed_row.updated_at, NOW());
    ELSIF TG_TABLE_NAME = 'automation_run_attempts' THEN
        projection_user_id := changed_row.user_id;
        SELECT run.automation_id
        INTO projection_automation_id
        FROM memory.automation_runs AS run
        WHERE run.id = changed_row.run_id;
        projection_updated_at := COALESCE(changed_row.updated_at, NOW());
    END IF;

    IF projection_user_id IS NOT NULL AND projection_automation_id IS NOT NULL THEN
        PERFORM pg_notify(
            'vestry_app_updates',
            json_build_object(
                'user_id', projection_user_id,
                'update', json_build_object(
                    'schema_version', 1,
                    'event', 'automation_projection_changed',
                    'automation_id', projection_automation_id,
                    'updated_at', projection_updated_at
                )
            )::TEXT
        );
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;

-- All inbox producers and mutations share this commit boundary. Identical
-- payloads coalesce within a transaction; clients reload actor-owned REST state.
CREATE OR REPLACE FUNCTION memory.publish_notification_projection_change()
RETURNS trigger LANGUAGE plpgsql SET search_path = memory, pg_temp AS $$
DECLARE owner_id TEXT;
BEGIN
    owner_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.user_id ELSE NEW.user_id END;
    PERFORM pg_notify('vestry_app_updates', json_build_object(
        'user_id', owner_id,
        'update', json_build_object(
            'schema_version', 1, 'event', 'notification_projection_changed'
        )
    )::text);
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS notifications_projection_change ON memory.notifications;
CREATE TRIGGER notifications_projection_change
AFTER INSERT OR UPDATE OR DELETE ON memory.notifications
FOR EACH ROW EXECUTE FUNCTION memory.publish_notification_projection_change();

CREATE INDEX IF NOT EXISTS notifications_owner_snooze
ON memory.notifications(user_id, snoozed_until)
WHERE deleted_at IS NULL AND snoozed_until IS NOT NULL;
