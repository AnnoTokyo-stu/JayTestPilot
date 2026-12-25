"""Add project model settings with secret references only."""

import sqlalchemy as sa
from alembic import op

revision = "0014_p3_model_config"
down_revision = "0013_p2_model_calls"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "project_model_configs",
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("secret_ref", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("project_model_configs")
