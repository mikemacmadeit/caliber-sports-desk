"""Retain checkout attempts across requests, processes and uncertain provider responses."""
from alembic import op
import sqlalchemy as sa

revision = "20261205_06"
down_revision = "20261205_05"
branch_labels = None
depends_on = None


def upgrade():
    if "billing_checkouts" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "billing_checkouts",
            sa.Column("user_id", sa.String(64), sa.ForeignKey("account_users.user_id"), primary_key=True),
            sa.Column("attempt_id", sa.String(64), nullable=False),
            sa.Column("parameters", sa.JSON(), nullable=False),
            sa.Column("session_id", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade():
    raise RuntimeError("Keep checkout attempts to prevent duplicate payments after a rollback.")
