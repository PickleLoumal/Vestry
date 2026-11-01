"""Journal writers capture category history once per distinct category."""

from pathlib import Path

from alembic.util import load_python_file

from alembic import op

revision = "20261016_0126"
down_revision = "20261016_0125"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("DROP TRIGGER category_snapshot_capture ON postings")
    op.execute("""CREATE OR REPLACE FUNCTION capture_vestry_category_snapshot()
    RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.scope_type = 'category' AND NEW.category_snapshot IS NULL THEN
            NEW.category_snapshot = vestry_category_snapshot(
                NEW.ledger_id, COALESCE(NEW.scope_ref_id, NEW.category_id));
        END IF;
        RETURN NEW;
    END $$""")


def downgrade():
    prior = load_python_file(Path(__file__).parent, "20260922_0104_category_history.py")
    for statement in prior.SNAPSHOT_SQL.split("-- statement"):
        statement = statement.strip()
        if statement.startswith("CREATE FUNCTION capture_vestry_category_snapshot"):
            op.execute(
                statement.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
            )
        elif statement.startswith(
            "CREATE TRIGGER category_snapshot_capture BEFORE INSERT ON postings"
        ):
            op.execute(statement)
