"""Freeze project asset versions, approvals and run evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0026_p5_compatibility"
down_revision = "0025_p4_synthetic_pilots"
branch_labels = None
depends_on = None


def common_columns():
    return [
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade():
    op.create_table(
        "compatibility_assets", *common_columns(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("asset_sha256", sa.String(64), nullable=False),
        sa.UniqueConstraint("project_id", "kind", "asset_sha256"),
    )
    op.create_table(
        "compatibility_runs", *common_columns(),
        sa.Column("asset_id", sa.String(32), sa.ForeignKey("compatibility_assets.id"), nullable=False),
        sa.Column("snapshot_id", sa.String(32), sa.ForeignKey("environment_snapshots.id"), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("approved_digest", sa.String(64)),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("evidence", sa.JSON()),
    )
    op.create_table(
        "compatibility_attachments",
        sa.Column("run_id", sa.String(32), sa.ForeignKey("compatibility_runs.id"), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("data", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_compatibility_runs_project_id", "compatibility_runs", ["project_id"])


def downgrade():
    op.drop_table("compatibility_attachments")
    op.drop_table("compatibility_runs")
    op.drop_table("compatibility_assets")
