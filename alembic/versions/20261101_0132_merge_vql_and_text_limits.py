"""Join the VQL schema and filename/diagnostic text-limit branches.

Both parent migrations retain their identities so databases already on either
branch can advance through the other branch without replaying applied changes.
"""

revision = "20261101_0132"
down_revision = ("20261022_0131", "20261031_0123")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
