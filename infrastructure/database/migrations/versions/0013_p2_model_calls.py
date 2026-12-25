"""Track scoped model usage, estimates and separate receipt reconciliation."""

import sqlalchemy as sa
from alembic import op

revision = "0013_p2_model_calls"
down_revision = "0012_p2_knowledge_materials"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "model_calls",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("agent_tasks.id")),
        sa.Column("evaluation_id", sa.String(32), sa.ForeignKey("agent_evaluations.id")),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("reference", sa.String(180), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("sample_key", sa.String(110)),
        sa.Column("usage", sa.JSON(), nullable=False),
        sa.Column("estimate", sa.JSON()),
        sa.Column("receipt_line", sa.String(180)),
        sa.Column("bill", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "provider", "reference", name="uq_model_call_reference"),
        sa.UniqueConstraint("project_id", "provider", "receipt_line", name="uq_model_receipt_line"),
    )
    op.create_index("ix_model_call_period", "model_calls", ["project_id", "observed_at"])


def downgrade():
    op.drop_table("model_calls")
