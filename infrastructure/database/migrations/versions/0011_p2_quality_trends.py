"""Store point-in-time requirement coverage for quality reports."""

import sqlalchemy as sa
from alembic import op

revision = "0011_p2_quality_trends"
down_revision = "0010_p2_evaluation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "quality_coverage_snapshots",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("requirements", sa.JSON(), nullable=False),
    )
    op.create_index("ix_quality_coverage_history", "quality_coverage_snapshots",
                    ["project_id", "created_at"])


def downgrade():
    op.drop_table("quality_coverage_snapshots")
