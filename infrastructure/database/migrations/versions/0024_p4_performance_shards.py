"""Persist named performance shards and preserve the legacy single-run workflow."""

import sqlalchemy as sa
from alembic import op

revision = "0024_p4_performance_shards"
down_revision = "0023_p4_model_execution"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("performance_runs", sa.Column("node_count", sa.Integer()))
    op.create_table(
        "performance_shards",
        sa.Column("run_id", sa.String(32), sa.ForeignKey("performance_runs.id"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("node_id", sa.String(48), sa.ForeignKey("runner_nodes.id"), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("rate", sa.Integer(), nullable=False),
        sa.Column("vus", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("result", sa.JSON()),
        sa.Column("cleanup", sa.String(20)),
    )
    op.create_index("ix_performance_shards_node_id", "performance_shards", ["node_id"])


def downgrade():
    op.drop_table("performance_shards")
    op.drop_column("performance_runs", "node_count")
