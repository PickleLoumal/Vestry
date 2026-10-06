"""Allow Undo to append a revision while preserving the deletion audit record."""

from alembic import op

revision = "20261006_0109"
down_revision = "20261005_0108"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $migration$
        DECLARE
            definition text;
            old_clause text := $old$ELSIF journal_row.status IN ('posted', 'voided')
                  AND successor_count <> 0 THEN$old$;
            new_clause text := $new$ELSIF journal_row.status = 'posted'
                  AND successor_count <> 0 THEN$new$;
        BEGIN
            SELECT pg_get_functiondef('vestry_assert_journal_shape(uuid)'::regprocedure)
              INTO definition;
            IF strpos(definition, old_clause) = 0 THEN
                RAISE EXCEPTION 'Journal shape contract does not match the expected predecessor';
            END IF;
            EXECUTE replace(definition, old_clause, new_clause);
        END
        $migration$;
    """)


def downgrade() -> None:
    op.execute("""
        DO $migration$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM journal_entries AS deleted
                JOIN journal_entries AS successor
                  ON successor.supersedes_journal_entry_id = deleted.id
                WHERE deleted.status = 'voided'
            ) THEN
                RAISE EXCEPTION 'Cannot downgrade while restored transaction histories exist';
            END IF;
            EXECUTE replace(
                pg_get_functiondef('vestry_assert_journal_shape(uuid)'::regprocedure),
                'ELSIF journal_row.status = ''posted''',
                'ELSIF journal_row.status IN (''posted'', ''voided'')'
            );
        END
        $migration$;
    """)
