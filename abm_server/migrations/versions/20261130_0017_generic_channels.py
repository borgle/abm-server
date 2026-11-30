"""Generic creation channels and per-user brand kits.

Revision ID: 20261130_0017
Revises: 20261125_0016
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261130_0017"
down_revision: str | None = "20261125_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "creation_channels",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "slug", name="uq_creation_channels_user_slug"),
    )
    op.create_index(
        "ix_creation_channels_user_id", "creation_channels", ["user_id"]
    )
    op.create_table(
        "creation_brand_kits",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("brand_label", sa.String(length=32), nullable=True),
        sa.Column("accent_color", sa.String(length=7), nullable=True),
        sa.Column("tone_prompt", sa.Text(), nullable=True),
        sa.Column("xhs_cta_footer", sa.Text(), nullable=True),
        sa.Column("wechat_signature_md", sa.Text(), nullable=True),
        sa.Column("extras", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_creation_brand_kits_user"),
    )
    op.create_index(
        "ix_creation_brand_kits_user_id", "creation_brand_kits", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_creation_brand_kits_user_id", table_name="creation_brand_kits")
    op.drop_table("creation_brand_kits")
    op.drop_index("ix_creation_channels_user_id", table_name="creation_channels")
    op.drop_table("creation_channels")
