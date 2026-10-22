-- Only user Automations own inbox notifications. Existing hidden history stays
-- compatible with the read filter; no user notification is deleted.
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
