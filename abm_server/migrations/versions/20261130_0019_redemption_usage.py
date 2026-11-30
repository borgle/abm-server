"""track who redeemed a redemption code and when

Revision ID: 20261130_0019
Revises: 20261130_0018
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261130_0019"
down_revision = "20261130_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("redemption_codes") as batch:
        batch.add_column(sa.Column("used_by_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("used_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_redemption_codes_used_by_user_id",
            "users",
            ["used_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("redemption_codes") as batch:
        batch.drop_constraint("fk_redemption_codes_used_by_user_id", type_="foreignkey")
        batch.drop_column("used_at")
        batch.drop_column("used_by_user_id")
