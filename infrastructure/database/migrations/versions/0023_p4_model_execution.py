"""Project quota and replay state for explicitly submitted model calls."""
import sqlalchemy as sa
from alembic import op

revision = "0023_p4_model_execution"
down_revision = "0022_p4_runner_nodes"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "model_invocations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "idempotency_key", name="uq_model_invocation_request"),
    )
    op.create_index("ix_model_invocations_project_id", "model_invocations", ["project_id"])


def downgrade():
    op.drop_table("model_invocations")
