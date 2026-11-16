"""Publish ledger projection hints from the existing commit-ordered outbox."""

from alembic import op

revision = "20261115_0133"
down_revision = "20261101_0132"
branch_labels = None
depends_on = None

CREATE_FUNCTION_SQL = """
CREATE FUNCTION vestry_notify_ledger_projection() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    final_payload jsonb;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.payload IS NOT DISTINCT FROM OLD.payload THEN
        RETURN NULL;
    END IF;
    -- Deferred triggers see the merged transaction payload. Every trigger for
    -- this event emits an identical hint, coalesced by PostgreSQL at COMMIT.
    SELECT payload INTO final_payload FROM mission_ledger_event_outbox
    WHERE id = NEW.id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    PERFORM pg_notify('vestry_ledger_updates', json_build_object(
        'user_id', NEW.user_id,
        'update', json_build_object(
            'schema_version', 1,
            'event', 'ledger_projection_changed',
            'ledger_id', NEW.ledger_id,
            'recurring_changed',
                COALESCE((final_payload->'changed_sources') ?| ARRAY['subscriptions','installments'], false)
        )
    )::text);
    RETURN NEW;
END;
$$;
"""

CREATE_TRIGGER_SQL = """
CREATE CONSTRAINT TRIGGER trg_ledger_projection_notification
AFTER INSERT OR UPDATE ON mission_ledger_event_outbox
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION vestry_notify_ledger_projection();
"""


def upgrade() -> None:
    op.execute(CREATE_FUNCTION_SQL)
    op.execute(CREATE_TRIGGER_SQL)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER trg_ledger_projection_notification ON mission_ledger_event_outbox"
    )
    op.execute("DROP FUNCTION vestry_notify_ledger_projection()")
