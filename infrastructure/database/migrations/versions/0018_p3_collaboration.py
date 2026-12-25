"""Store scored collaboration benchmark rounds."""

import sqlalchemy as sa
from alembic import op

revision = "0018_p3_collaboration"
down_revision = "0017_p3_performance"


def upgrade() -> None:
    op.create_table(
        "collaboration_rounds",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("metadata_json", sa.JSON, nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "digest", name="uq_collaboration_round"),
    )


def downgrade() -> None:
    op.drop_table("collaboration_rounds")
