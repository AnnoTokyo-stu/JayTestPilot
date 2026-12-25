"""Persist approval-bound synthetic Android and TCP pilot evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0025_p4_synthetic_pilots"
down_revision = "0024_p4_performance_shards"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "synthetic_pilot_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("snapshot_id", sa.String(32), sa.ForeignKey("environment_snapshots.id"), nullable=False),
        sa.Column("created_by", sa.String(32), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("owner_id", sa.String(32), sa.ForeignKey("accounts.id")),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("scenario", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("approved_digest", sa.String(64)),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("screenshot", sa.LargeBinary()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_synthetic_pilot_runs_project_id", "synthetic_pilot_runs", ["project_id"])
    op.create_index("ix_synthetic_pilot_runs_owner_id", "synthetic_pilot_runs", ["owner_id"])


def downgrade():
    op.drop_table("synthetic_pilot_runs")
