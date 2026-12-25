"""Enterprise OIDC challenges, identity mappings and browser sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0020_p4_oidc"
down_revision = "0019_p4_organizations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("oidc_issuer", sa.String(400)))
    op.add_column("accounts", sa.Column("oidc_subject", sa.String(255)))
    op.create_unique_constraint("uq_accounts_oidc_identity", "accounts", ["oidc_issuer", "oidc_subject"])
    op.create_table(
        "oidc_challenges",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("browser_hash", sa.String(64), nullable=False),
        sa.Column("nonce", sa.String(64), nullable=False),
        sa.Column("verifier", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oidc_challenges_expires_at", "oidc_challenges", ["expires_at"])
    op.create_table(
        "dashboard_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("issuer", sa.String(400), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dashboard_sessions_account_id", "dashboard_sessions", ["account_id"])
    op.create_index("ix_dashboard_sessions_expires_at", "dashboard_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_table("dashboard_sessions")
    op.drop_table("oidc_challenges")
    op.drop_constraint("uq_accounts_oidc_identity", "accounts", type_="unique")
    op.drop_column("accounts", "oidc_subject")
    op.drop_column("accounts", "oidc_issuer")
