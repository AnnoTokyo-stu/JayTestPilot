"""P1-04 sequential flows, preflight evidence and LangGraph checkpoints."""

import sqlalchemy as sa
from alembic import op
from langgraph.checkpoint.postgres import PostgresSaver

revision = "0003_p1_04_flow_review"
down_revision = "0002_p1_03_api_assets"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    # The saver owns its schema migrations, including concurrent index creation.
    with op.get_context().autocommit_block():
        PostgresSaver(op.get_bind().connection.driver_connection).setup()
    op.create_table(
        "api_business_flows",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("fixtures", sa.JSON(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("project_id", "name", "revision", name="uq_api_flow_revision"),
    )
    op.create_table(
        "preflight_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("flow_id", sa.String(32), sa.ForeignKey("api_business_flows.id"), nullable=False),
        sa.Column(
            "environment_id", sa.String(32), sa.ForeignKey("environments.id"), nullable=False
        ),
        sa.Column(
            "environment_snapshot_id",
            sa.String(32),
            sa.ForeignKey("environment_snapshots.id"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.Column("ir", sa.JSON()),
        sa.Column("script", sa.Text()),
        sa.Column("script_sha256", sa.String(64)),
        sa.Column("digest", sa.String(64)),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_preflight_runs_project_id", "preflight_runs", ["project_id"])


def downgrade() -> None:
    op.drop_table("preflight_runs")
    op.drop_table("api_business_flows")
    # Keep shared checkpoint tables and historical approvals on schema downgrade.
