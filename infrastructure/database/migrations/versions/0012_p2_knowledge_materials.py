"""Store immutable structured knowledge originals."""

import sqlalchemy as sa
from alembic import op

revision = "0012_p2_knowledge_materials"
down_revision = "0011_p2_quality_trends"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_materials",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("image", sa.LargeBinary()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "project_id", "kind", "source", "revision", name="uq_material_revision"
        ),
    )


def downgrade():
    op.drop_table("knowledge_materials")
