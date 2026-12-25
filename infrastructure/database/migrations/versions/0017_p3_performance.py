"""Save immutable approved performance scenarios and results."""

import sqlalchemy as sa
from alembic import op

revision = "0017_p3_performance"
down_revision = "0016_p3_defect_candidates"


def upgrade() -> None:
    op.create_table(
        "performance_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("snapshot_id", sa.String(32), sa.ForeignKey("environment_snapshots.id"), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("scenario", sa.JSON, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("approved_digest", sa.String(64)),
        sa.Column("cancel_requested", sa.Boolean, nullable=False),
        sa.Column("result", sa.JSON),
        sa.Column("cleanup", sa.String(20)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_performance_runs_project_id", "performance_runs", ["project_id"])


def downgrade() -> None:
    op.drop_table("performance_runs")
