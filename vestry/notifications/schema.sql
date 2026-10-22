CREATE TABLE IF NOT EXISTS memory.notifications (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    event_key TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('memory', 'subscription', 'installment', 'budget', 'usage', 'automation')),
    severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    href TEXT NOT NULL CHECK (href LIKE '/%' AND href NOT LIKE '//%'),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    read_at TIMESTAMPTZ,
    UNIQUE (user_id, event_key)
);
ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS favorite BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS snoozed_until TIMESTAMPTZ;
ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS source_id TEXT;
CREATE INDEX IF NOT EXISTS notifications_owner_page ON memory.notifications(user_id, id DESC);
CREATE INDEX IF NOT EXISTS notifications_owner_unread ON memory.notifications(user_id, id DESC) WHERE read_at IS NULL;
CREATE TABLE IF NOT EXISTS memory.notification_source_cursors (
    user_id TEXT NOT NULL,
    source TEXT NOT NULL,
    cursor TEXT NOT NULL,
    PRIMARY KEY (user_id, source)
);
CREATE OR REPLACE FUNCTION memory.notify_automation_result() RETURNS trigger
LANGUAGE plpgsql SET search_path = memory, pg_temp AS $$
DECLARE task_name TEXT;
BEGIN
    IF NEW.status IN ('succeeded', 'failed') AND NEW.status IS DISTINCT FROM OLD.status THEN
        SELECT name INTO task_name FROM memory.automations
        WHERE id = NEW.automation_id AND kind = 'user';
        -- System insights update their own projection, never the inbox.
        IF NOT FOUND THEN RETURN NEW; END IF;
        INSERT INTO memory.notifications(user_id, event_key, category, severity, title, body, href, occurred_at)
        VALUES (NEW.user_id, 'automation:' || NEW.id || ':' || NEW.status, 'automation',
            CASE WHEN NEW.status = 'succeeded' THEN 'info' ELSE 'error' END,
            COALESCE(NEW.result->>'title', task_name, 'Automation'),
            COALESCE(NEW.result->>'summary', NEW.error, task_name, ''), '/automations/' || NEW.automation_id,
            COALESCE(NEW.completed_at, NOW()))
        ON CONFLICT (user_id, event_key) DO NOTHING;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS notification_automation_result ON memory.automation_runs;
CREATE TRIGGER notification_automation_result AFTER UPDATE OF status ON memory.automation_runs
FOR EACH ROW EXECUTE FUNCTION memory.notify_automation_result();
ALTER TABLE memory.notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.notification_source_cursors ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS notifications_owner_all ON memory.notifications;
CREATE POLICY notifications_owner_all ON memory.notifications FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));
DROP POLICY IF EXISTS notification_cursors_owner_all ON memory.notification_source_cursors;
CREATE POLICY notification_cursors_owner_all ON memory.notification_source_cursors FOR ALL
USING (user_id = current_setting('app.current_user_id', true))
WITH CHECK (user_id = current_setting('app.current_user_id', true));
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vestry_memory') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON memory.notifications,
            memory.notification_source_cursors TO vestry_memory;
        GRANT USAGE, SELECT ON SEQUENCE memory.notifications_id_seq TO vestry_memory;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS notifications_owner_chronology ON memory.notifications(user_id, occurred_at DESC, id DESC);

ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS payment_amount NUMERIC;
ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS payment_currency TEXT;
ALTER TABLE memory.notifications ADD COLUMN IF NOT EXISTS payment_date DATE;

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
