"""Immutable Agent Evaluation results and provenance."""

import sqlalchemy as sa
from alembic import op

revision = "0010_p2_evaluation"
down_revision = "0009_p2_skills"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_evaluations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "digest", name="uq_agent_evaluation_digest"),
    )
    op.create_index("ix_agent_evaluation_history", "agent_evaluations", ["project_id", "created_at"])


def downgrade():
    op.drop_table("agent_evaluations")
