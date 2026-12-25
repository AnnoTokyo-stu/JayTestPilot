"""Track results reported by external CI builds."""

import sqlalchemy as sa
from alembic import op

revision = "0015_p3_ci_builds"
down_revision = "0014_p3_model_config"


def upgrade() -> None:
    op.create_table(
        "ci_builds",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("build", sa.String(128), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "source", "build", "attempt", name="uq_ci_build"),
    )


def downgrade() -> None:
    op.drop_table("ci_builds")
