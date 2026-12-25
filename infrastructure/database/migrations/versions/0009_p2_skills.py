"""Versioned project skills, validation results, and traceable applications."""

import sqlalchemy as sa
from alembic import op

revision = "0009_p2_skills"
down_revision = "0008_p2_knowledge"
branch_labels = None
depends_on = None


def _timestamps():
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade():
    op.create_table(
        "skill_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False
        ),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("knowledge_id", sa.String(32), sa.ForeignKey("knowledge_sources.id")),
        sa.Column("validation", sa.JSON()),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("visibility", sa.String(16), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("project_id", "key", "revision", name="uq_skill_revision"),
    )
    op.create_index(
        "ix_skill_publication", "skill_versions", ["project_id", "key", "status"]
    )
    op.create_table(
        "skill_usages",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False
        ),
        sa.Column(
            "skill_version_id",
            sa.String(32),
            sa.ForeignKey("skill_versions.id"),
            nullable=False,
        ),
        sa.Column("target_id", sa.String(32), nullable=False),
        sa.Column("target_kind", sa.String(16), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("diagnosis", sa.JSON()),
        sa.Column("digest", sa.String(64), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("project_id", "digest", name="uq_skill_usage_digest"),
    )
    op.create_index(
        "ix_skill_usage_version",
        "skill_usages",
        ["project_id", "skill_version_id", "created_at"],
    )


def downgrade():
    op.drop_table("skill_usages")
    op.drop_table("skill_versions")
