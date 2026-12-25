"""P1-05 execution attempts, step evidence and cancellation."""

import sqlalchemy as sa
from alembic import op

revision = "0004_p1_05_execution"
down_revision = "0003_p1_04_flow_review"
branch_labels = None
depends_on = None
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("agent_tasks", sa.Column("preflight_id", sa.String(32)))
    op.create_foreign_key(
        "fk_task_preflight", "agent_tasks", "preflight_runs", ["preflight_id"], ["id"]
    )
    op.create_unique_constraint("uq_task_preflight", "agent_tasks", ["preflight_id"])
    op.add_column(
        "agent_tasks",
        sa.Column("cancel_requested", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_table(
        "execution_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("agent_tasks.id"), nullable=False),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("deadline_at", TS, nullable=False),
        sa.Column("finished_at", TS),
        sa.Column("launch_attempted", sa.Boolean(), nullable=False),
        sa.Column("result_status", sa.String(32)),
        sa.Column("reason_code", sa.String(64)),
        sa.Column("exit_code", sa.Integer()),
        sa.Column("cleanup_status", sa.String(32), nullable=False),
        sa.Column("evidence_status", sa.String(32), nullable=False),
        sa.Column("side_effects", sa.String(32), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("task_id", "attempt", name="uq_execution_run_attempt"),
    )
    op.create_table(
        "execution_steps",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("run_id", sa.String(32), sa.ForeignKey("execution_runs.id"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.UniqueConstraint("run_id", "ordinal", name="uq_execution_step_ordinal"),
    )
    op.create_table(
        "evidence_artifacts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("execution_runs.id"), nullable=False, unique=True
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("evidence_artifacts")
    op.drop_table("execution_steps")
    op.drop_table("execution_runs")
    op.drop_column("agent_tasks", "cancel_requested")
    op.drop_constraint("uq_task_preflight", "agent_tasks", type_="unique")
    op.drop_constraint("fk_task_preflight", "agent_tasks", type_="foreignkey")
    op.drop_column("agent_tasks", "preflight_id")
