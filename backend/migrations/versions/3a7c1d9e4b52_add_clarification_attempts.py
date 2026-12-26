"""add clarification attempts counter

Revision ID: 3a7c1d9e4b52
Revises: 2f6b1d9a7c31
Create Date: 2026-12-22 19:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3a7c1d9e4b52"
down_revision: str | Sequence[str] | None = "2f6b1d9a7c31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("conversations")}
    if "clarification_attempts" not in columns:
        op.add_column(
            "conversations",
            sa.Column(
                "clarification_attempts",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("conversations")}
    if "clarification_attempts" in columns:
        with op.batch_alter_table("conversations", schema=None) as batch_op:
            batch_op.drop_column("clarification_attempts")
