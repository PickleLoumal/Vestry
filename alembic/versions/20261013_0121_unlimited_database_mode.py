"""Allow the user's direct database execution mode."""

from alembic import op

revision = "20261013_0121"
down_revision = "20261013_0120"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_proposal_approval_mode", "proposal_approval_preferences")
    op.create_check_constraint(
        "ck_proposal_approval_mode",
        "proposal_approval_preferences",
        "mode IN ('manual', 'approve_for_me', 'unlimited')",
    )


def downgrade():
    op.execute(
        "UPDATE proposal_approval_preferences SET mode = 'manual' WHERE mode = 'unlimited'"
    )
    op.drop_constraint("ck_proposal_approval_mode", "proposal_approval_preferences")
    op.create_check_constraint(
        "ck_proposal_approval_mode",
        "proposal_approval_preferences",
        "mode IN ('manual', 'approve_for_me')",
    )
