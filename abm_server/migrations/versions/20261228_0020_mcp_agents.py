"""Add MCP agents and move browser binding to agents.

Revision ID: 20261228_0020
Revises: 20261130_0019
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261228_0020"
down_revision: str | None = "20261130_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OAUTH_TABLES = (
    "oauth_authorization_codes",
    "oauth_access_tokens",
    "oauth_refresh_tokens",
)


def upgrade() -> None:
    bind = op.get_bind()
    for table in OAUTH_TABLES:
        bind.execute(sa.text(f"DELETE FROM {table}"))

    op.create_table(
        "mcp_agents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("connection_mode", sa.String(length=16), nullable=False, server_default="all"),
        sa.Column("connection_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mcp_agents_user_revoked", "mcp_agents", ["user_id", "revoked_at"])
    op.create_index("ix_mcp_agents_user_client", "mcp_agents", ["user_id", "client_id"])

    for table in OAUTH_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_column("connection_ids")
            batch.drop_column("connection_mode")
            batch.add_column(sa.Column("agent_id", sa.String(length=36), nullable=False))
            batch.create_foreign_key(
                f"fk_{table}_agent_id",
                "mcp_agents",
                ["agent_id"],
                ["id"],
                ondelete="CASCADE",
            )
            batch.create_index(f"ix_{table}_agent_id", ["agent_id"])


def downgrade() -> None:
    for table in OAUTH_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_agent_id")
            batch.drop_constraint(f"fk_{table}_agent_id", type_="foreignkey")
            batch.drop_column("agent_id")
            batch.add_column(
                sa.Column(
                    "connection_mode",
                    sa.String(length=16),
                    nullable=False,
                    server_default="auto",
                )
            )
            batch.add_column(
                sa.Column(
                    "connection_ids",
                    sa.JSON(),
                    nullable=False,
                    server_default=sa.text("'[]'"),
                )
            )
    op.drop_index("ix_mcp_agents_user_client", table_name="mcp_agents")
    op.drop_index("ix_mcp_agents_user_revoked", table_name="mcp_agents")
    op.drop_table("mcp_agents")
