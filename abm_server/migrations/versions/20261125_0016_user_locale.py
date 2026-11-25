"""Add a per-account UI language preference.

Emails used to ship both languages because the server had no idea which one the
recipient reads. Storing the preference lets us send a single language and keeps
the switch in the web UI as the source of truth.

Revision ID: 20261125_0016
Revises: 20261103_0015
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261125_0016"
down_revision: str | None = "20261103_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("locale", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("locale")
