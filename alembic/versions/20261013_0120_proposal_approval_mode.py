"""Actor-owned automatic proposal approval grants and execution audit."""

from alembic import op

revision = "20261013_0120"
down_revision = "20261013_0119"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE proposal_approval_preferences (
            actor varchar(256) PRIMARY KEY,
            mode varchar(32) NOT NULL,
            grant_id varchar(36) NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT ck_proposal_approval_mode CHECK (mode IN ('manual', 'approve_for_me'))
        )
    """)
    op.execute("ALTER TABLE proposal_groups ADD COLUMN approval_grant jsonb")
    op.execute("ALTER TABLE proposal_groups ADD COLUMN automatic_approval_error text")


def downgrade():
    op.drop_column("proposal_groups", "automatic_approval_error")
    op.drop_column("proposal_groups", "approval_grant")
    op.drop_table("proposal_approval_preferences")
