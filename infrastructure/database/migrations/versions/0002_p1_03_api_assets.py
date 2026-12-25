"""P1-03 API specifications, operations and dependency review."""

import sqlalchemy as sa
from alembic import op

revision = "0002_p1_03_api_assets"
down_revision = "0001_p1_02_initial"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "api_specs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("openapi_version", sa.Text(), nullable=False),
        sa.Column("document_version", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("project_id", "source", "digest", name="uq_api_specs_source_digest"),
        sa.UniqueConstraint(
            "project_id", "source", "revision", name="uq_api_specs_source_revision"
        ),
    )
    op.create_table(
        "api_operations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("api_spec_id", sa.String(32), sa.ForeignKey("api_specs.id"), nullable=False),
        sa.Column("operation_id", sa.Text(), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("request_body", sa.JSON()),
        sa.Column("responses", sa.JSON(), nullable=False),
        sa.Column("security", sa.JSON(), nullable=False),
        sa.UniqueConstraint("api_spec_id", "operation_id", name="uq_api_operations_spec_id"),
    )
    op.create_table(
        "api_dependencies",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column(
            "source_endpoint_id", sa.String(32), sa.ForeignKey("api_operations.id"), nullable=False
        ),
        sa.Column(
            "target_endpoint_id", sa.String(32), sa.ForeignKey("api_operations.id"), nullable=False
        ),
        sa.Column("dependency_type", sa.String(32), nullable=False),
        sa.Column("mapping", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_ref", sa.Text()),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reviewed_by", sa.String(200)),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_at", TS),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("project_id", "digest", name="uq_api_dependencies_project_digest"),
    )


def downgrade() -> None:
    op.drop_table("api_dependencies")
    op.drop_table("api_operations")
    op.drop_table("api_specs")
