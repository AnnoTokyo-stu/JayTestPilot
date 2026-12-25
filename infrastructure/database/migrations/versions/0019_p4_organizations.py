"""P4-02 组织、账号及项目授权。

Revision ID: 0019_p4_organizations
Revises: 0018_p3_collaboration
"""

import sqlalchemy as sa
from alembic import op

revision = "0019_p4_organizations"
down_revision = "0018_p3_collaboration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    organizations = op.create_table(
        "organizations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
    )
    op.bulk_insert(organizations, [{"id": "org_default", "name": "默认组织"}])
    op.add_column(
        "projects",
        sa.Column("organization_id", sa.String(32), nullable=False, server_default="org_default"),
    )
    op.create_foreign_key(
        "fk_projects_organization", "projects", "organizations", ["organization_id"], ["id"],
    )
    op.create_unique_constraint("uq_projects_organization_id", "projects", ["organization_id", "id"])
    op.create_unique_constraint("uq_projects_organization_name", "projects", ["organization_id", "name"])
    op.drop_constraint("projects_name_key", "projects", type_="unique")
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("actor", sa.String(80), nullable=False, unique=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("token_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint("kind IN ('human', 'mcp', 'ci', 'runner')", name="ck_account_kind"),
    )
    op.create_table(
        "organization_members",
        sa.Column("organization_id", sa.String(32), sa.ForeignKey("organizations.id"), primary_key=True),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("role", sa.String(12), nullable=False),
        sa.CheckConstraint("role IN ('admin', 'member')", name="ck_organization_member_role"),
    )
    op.create_index("ix_organization_members_account_id", "organization_members", ["account_id"])
    op.create_table(
        "project_members",
        sa.Column("organization_id", sa.String(32), nullable=False),
        sa.Column("project_id", sa.String(32), primary_key=True),
        sa.Column("account_id", sa.String(32), primary_key=True),
        sa.Column("role", sa.String(12), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"], ["projects.organization_id", "projects.id"],
            name="fk_project_member_project",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "account_id"],
            ["organization_members.organization_id", "organization_members.account_id"],
            name="fk_project_member_organization_member", ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "role IN ('admin', 'operator', 'reviewer', 'viewer')", name="ck_project_member_role",
        ),
    )
    op.create_index("ix_project_members_account_id", "project_members", ["account_id"])


def downgrade() -> None:
    # Dropping the tenant boundary would expose newly provisioned organizations.
    # Restore the pre-upgrade backup to return to the old schema.
    raise RuntimeError("Restore a pre-upgrade backup to return to the stage 3 tenant schema")
