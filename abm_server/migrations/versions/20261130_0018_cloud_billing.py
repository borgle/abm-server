"""Permanent credit wallets, billing orders, redemption codes and referrals.

Revision ID: 20261130_0018
Revises: 20261130_0017
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261130_0018"
down_revision: str | None = "20261130_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_credit_wallets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("balance", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("lifetime_earned", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("lifetime_spent", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_user_credit_wallets_user"),
    )
    op.create_table(
        "credit_ledger_entries",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("delta", sa.BigInteger(), nullable=False),
        sa.Column("balance_after", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("reference", sa.String(length=160), nullable=True),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "reference", name="uq_credit_ledger_user_reference"),
    )
    op.create_index(
        "ix_credit_ledger_user_created",
        "credit_ledger_entries",
        ["user_id", "created_at"],
    )
    op.create_table(
        "billing_orders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="subscription"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("plan_code", sa.String(length=16), nullable=True),
        sa.Column("credits", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="CNY"),
        sa.Column("channel", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("external_trade_no", sa.String(length=160), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "external_trade_no", name="uq_billing_orders_external_trade_no"
        ),
    )
    op.create_index(
        "ix_billing_orders_user_created", "billing_orders", ["user_id", "created_at"]
    )
    op.create_index("ix_billing_orders_status", "billing_orders", ["status"])
    op.create_table(
        "redemption_codes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("code_prefix", sa.String(length=24), nullable=False, server_default=""),
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="credits"),
        sa.Column("plan_code", sa.String(length=16), nullable=True),
        sa.Column("duration_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("credits", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("max_uses", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("disabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code_hash", name="uq_redemption_codes_code_hash"),
    )
    op.create_index("ix_redemption_codes_created", "redemption_codes", ["created_at"])
    op.create_table(
        "referrals",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("code", sa.String(length=24), nullable=False),
        sa.Column(
            "inviter_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invitee_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("inviter_credits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("invitee_credits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rewarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("code", name="uq_referrals_code"),
        sa.UniqueConstraint("invitee_user_id", name="uq_referrals_invitee"),
    )
    op.create_index("ix_referrals_inviter", "referrals", ["inviter_user_id"])


def downgrade() -> None:
    op.drop_index("ix_referrals_inviter", table_name="referrals")
    op.drop_table("referrals")
    op.drop_index("ix_redemption_codes_created", table_name="redemption_codes")
    op.drop_table("redemption_codes")
    op.drop_index("ix_billing_orders_status", table_name="billing_orders")
    op.drop_index("ix_billing_orders_user_created", table_name="billing_orders")
    op.drop_table("billing_orders")
    op.drop_index("ix_credit_ledger_user_created", table_name="credit_ledger_entries")
    op.drop_table("credit_ledger_entries")
    op.drop_table("user_credit_wallets")
