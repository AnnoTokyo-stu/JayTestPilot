"""Lifecycle and idempotent external work-item reference for reviewed defects."""
import sqlalchemy as sa
from alembic import op

revision = "0021_p4_defect_tracking"
down_revision = "0020_p4_oidc"
branch_labels = None
depends_on = None


def upgrade():
    for column in ("lifecycle", "external_issue"):
        op.add_column("defect_candidates", sa.Column(column, sa.JSON(), nullable=False, server_default="{}"))


def downgrade():
    op.drop_column("defect_candidates", "external_issue")
    op.drop_column("defect_candidates", "lifecycle")
