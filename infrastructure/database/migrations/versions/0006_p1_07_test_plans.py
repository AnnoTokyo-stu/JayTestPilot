"""P1-07 versioned suites, plans and persisted serial execution."""

import sqlalchemy as sa
from alembic import op

revision = "0006_p1_07_test_plans"
down_revision = "0005_p1_06_web_assets"
branch_labels = None
depends_on = None
TS = sa.DateTime(timezone=True)


def _scoped_columns():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "test_suites",
        *_scoped_columns(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.UniqueConstraint("project_id", "name", "revision", name="uq_test_suite_revision"),
    )
    op.create_table(
        "test_plans",
        *_scoped_columns(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("suite_ids", sa.JSON(), nullable=False),
        sa.Column("failure_policy", sa.String(24), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.UniqueConstraint("project_id", "name", "revision", name="uq_test_plan_revision"),
    )
    op.create_table(
        "plan_runs",
        *_scoped_columns(),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64)),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("finished_at", TS),
        sa.UniqueConstraint("project_id", "idempotency_key", name="uq_plan_run_key"),
    )
    op.create_index("ix_plan_runs_status_updated", "plan_runs", ["status", "updated_at"])
    op.add_column("agent_tasks", sa.Column("plan_run_id", sa.String(32)))
    op.add_column("agent_tasks", sa.Column("plan_position", sa.Integer()))
    op.create_foreign_key("fk_task_plan_run", "agent_tasks", "plan_runs", ["plan_run_id"], ["id"])
    op.create_unique_constraint(
        "uq_task_plan_position", "agent_tasks", ["plan_run_id", "plan_position"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_task_plan_position", "agent_tasks", type_="unique")
    op.drop_constraint("fk_task_plan_run", "agent_tasks", type_="foreignkey")
    op.drop_column("agent_tasks", "plan_position")
    op.drop_column("agent_tasks", "plan_run_id")
    op.drop_table("plan_runs")
    op.drop_table("test_plans")
    op.drop_table("test_suites")
