"""Versioned shared fixtures and immutable references in API preflight."""

import sqlalchemy as sa
from alembic import op

revision = "0007_p1_09_shared_fixtures"
down_revision = "0006_p1_07_test_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "shared_fixtures",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("review_status", sa.String(32), nullable=False),
        sa.Column("reviewed_by", sa.String(200)),
        sa.Column("reviewed_at", timestamp),
        sa.Column("review_note", sa.Text()),
        sa.Column("created_at", timestamp, nullable=False),
        sa.Column("updated_at", timestamp, nullable=False),
        sa.UniqueConstraint("project_id", "name", "revision", name="uq_shared_fixture_revision"),
    )
    op.add_column("preflight_runs", sa.Column("fixture_bindings", sa.JSON()))


def downgrade() -> None:
    op.drop_column("preflight_runs", "fixture_bindings")
    op.drop_table("shared_fixtures")
