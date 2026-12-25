"""Worker heartbeats and physical ownership of a run."""
import sqlalchemy as sa
from alembic import op

revision = "0022_p4_runner_nodes"
down_revision = "0021_p4_defect_tracking"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "runner_nodes",
        sa.Column("id", sa.String(48), primary_key=True),
        sa.Column("actor_id", sa.String(32), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("project_ids", sa.JSON(), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resources", sa.JSON(), nullable=False),
        sa.Column("draining", sa.Boolean(), nullable=False),
    )
    op.add_column("execution_runs", sa.Column("runner_node_id", sa.String(48)))
    op.create_index("ix_execution_runs_runner_node_id", "execution_runs", ["runner_node_id"])


def downgrade():
    op.drop_index("ix_execution_runs_runner_node_id", table_name="execution_runs")
    op.drop_column("execution_runs", "runner_node_id")
    op.drop_table("runner_nodes")
