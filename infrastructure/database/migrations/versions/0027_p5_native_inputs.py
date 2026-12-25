"""Retain approved inputs and cleanup for native workers."""

import sqlalchemy as sa
from alembic import op

revision = "0027_p5_native_inputs"
down_revision = "0026_p5_compatibility"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("compatibility_runs", sa.Column("inputs", sa.JSON()))
    op.add_column("compatibility_runs", sa.Column("cleanup", sa.String(16)))
    op.add_column("compatibility_runs", sa.Column(
        "cancel_requested", sa.Boolean(), server_default=sa.false(), nullable=False,
    ))


def downgrade():
    for column in ("cancel_requested", "cleanup", "inputs"):
        op.drop_column("compatibility_runs", column)
