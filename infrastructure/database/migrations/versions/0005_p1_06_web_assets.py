"""P1-06 source documents, versioned cases and Web execution artifacts."""

import sqlalchemy as sa
from alembic import op

revision = "0005_p1_06_web_assets"
down_revision = "0004_p1_05_execution"
branch_labels = None
depends_on = None


def _ref(name, table, *, nullable=False):
    return sa.Column(name, sa.String(32), sa.ForeignKey(f"{table}.id"), nullable=nullable)


def _timestamps():
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "project_documents",
        sa.Column("id", sa.String(32), primary_key=True),
        _ref("project_id", "projects"),
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("original", sa.LargeBinary(), nullable=False),
        sa.Column("segments", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("project_id", "source", "revision", name="uq_prd_revision"),
    )
    op.create_table(
        "document_requirements",
        sa.Column("id", sa.String(32), primary_key=True),
        _ref("project_id", "projects"),
        _ref("document_id", "project_documents"),
        sa.Column("source_location", sa.String(80), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("unresolved", sa.JSON(), nullable=False),
        sa.Column("review_status", sa.String(32), nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "ix_document_requirements_document_id", "document_requirements", ["document_id"]
    )
    op.create_table(
        "test_case_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("case_id", sa.String(32), nullable=False),
        _ref("project_id", "projects"),
        _ref("requirement_id", "document_requirements"),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_location", sa.String(80), nullable=False),
        sa.Column("scenario", sa.String(32)),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("expected", sa.Text()),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("review_status", sa.String(32), nullable=False),
        sa.Column("reviewed_by", sa.String(200)),
        *_timestamps(),
        sa.UniqueConstraint("case_id", "revision", name="uq_test_case_revision"),
    )
    op.create_index(
        "ix_test_case_versions_requirement_id", "test_case_versions", ["requirement_id"]
    )
    op.create_table(
        "web_artifacts",
        sa.Column("id", sa.String(32), primary_key=True),
        _ref("project_id", "projects"),
        _ref("environment_id", "environments"),
        _ref("environment_snapshot_id", "environment_snapshots"),
        _ref("case_version_id", "test_case_versions", nullable=True),
        _ref("page_snapshot_id", "web_artifacts", nullable=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("ir", sa.JSON(), nullable=False),
        sa.Column("detail", sa.JSON()),
        sa.Column("script", sa.Text(), nullable=False),
        sa.Column("script_sha256", sa.String(64), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_web_artifacts_case_version_id", "web_artifacts", ["case_version_id"])
    op.add_column("agent_tasks", sa.Column("web_artifact_id", sa.String(32)))
    op.create_foreign_key(
        "fk_task_web_artifact", "agent_tasks", "web_artifacts", ["web_artifact_id"], ["id"]
    )
    op.create_unique_constraint("uq_task_web_artifact", "agent_tasks", ["web_artifact_id"])
    op.create_table(
        "execution_attachments",
        sa.Column("id", sa.String(32), primary_key=True),
        _ref("run_id", "execution_runs"),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.UniqueConstraint("run_id", "kind", name="uq_run_attachment_kind"),
    )


def downgrade() -> None:
    op.drop_table("execution_attachments")
    op.drop_constraint("uq_task_web_artifact", "agent_tasks", type_="unique")
    op.drop_constraint("fk_task_web_artifact", "agent_tasks", type_="foreignkey")
    op.drop_column("agent_tasks", "web_artifact_id")
    op.drop_table("web_artifacts")
    op.drop_table("test_case_versions")
    op.drop_table("document_requirements")
    op.drop_table("project_documents")
