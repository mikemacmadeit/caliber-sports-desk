"""Keep official ATS corrections without overwriting original grades."""
from alembic import op
import sqlalchemy as sa

revision = "20261205_07"
down_revision = "20261205_06"
branch_labels = None
depends_on = None


def upgrade():
    if "ats_corrections" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table("ats_corrections",
        sa.Column("correction_id", sa.String(64), primary_key=True),
        sa.Column("ats_id", sa.String(64), sa.ForeignKey("ats_predictions.ats_id"), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("home_score", sa.Integer(), nullable=True),
        sa.Column("away_score", sa.Integer(), nullable=True),
        sa.Column("actual_margin", sa.Float(), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("official_source", sa.String(128), nullable=False),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("flat_stake_return", sa.Float(), nullable=True))
    op.create_index("ix_ats_corrections_ats_id", "ats_corrections", ["ats_id"])


def downgrade():
    raise RuntimeError("Retain official ATS corrections when rolling application code back.")
