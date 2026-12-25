"""Record project-scoped defect triage."""

import sqlalchemy as sa
from alembic import op

revision = "0016_p3_defect_candidates"
down_revision = "0015_p3_ci_builds"


def upgrade() -> None:
    op.create_table(
        "defect_candidates",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("run_id", sa.String(32), sa.ForeignKey("execution_runs.id"), nullable=False),
        sa.Column("step_id", sa.String(32), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("fingerprint", sa.JSON, nullable=False),
        sa.Column("review_note", sa.String(1000)),
        sa.Column("duplicate_of", sa.String(32), sa.ForeignKey("defect_candidates.id")),
        sa.Column("issue_url", sa.String(1000)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "run_id", "step_id", name="uq_defect_candidate_source"),
    )


def downgrade() -> None:
    op.drop_table("defect_candidates")
