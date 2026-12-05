"""Preserve Stripe cancellation dates without guessing older renewal settings."""
from alembic import op
import sqlalchemy as sa

revision = "20261205_05"
down_revision = "20261116_04"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("account_users")}
    if "cancel_at_period_end" not in columns:
        op.add_column("account_users", sa.Column("cancel_at_period_end", sa.Boolean(), nullable=True))
    if "cancel_at" not in columns:
        op.add_column("account_users", sa.Column("cancel_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    raise RuntimeError("Retain billing cancellation details when rolling application code back.")
