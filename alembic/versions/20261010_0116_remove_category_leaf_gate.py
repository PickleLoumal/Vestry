"""Allow transaction categories at every level of the category hierarchy."""

from alembic import op

revision = "20261010_0116"
down_revision = "20261010_0115"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $migration$
        BEGIN
            EXECUTE replace(replace(
                pg_get_functiondef('vestry_assert_journal_shape(uuid)'::regprocedure),
                $old$                   OR EXISTS (
                       SELECT 1 FROM categories AS child
                       WHERE child.parent_id = journal_row.primary_category_id
                   )$old$,
                ''
            ), 'invalid or non-leaf primary category', 'invalid primary category');
        END
        $migration$;
    """)


def downgrade() -> None:
    # This repairs an obsolete business rule; no schema objects were added.
    pass
