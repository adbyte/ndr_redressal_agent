"""add operations fields and integration state

Revision ID: 2f6b1d9a7c31
Revises: 8945b22b7540
Create Date: 2026-12-22 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2f6b1d9a7c31"
down_revision: str | Sequence[str] | None = "8945b22b7540"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    shipment_columns = {column["name"] for column in inspector.get_columns("shipments")}
    if "attempt_no" not in shipment_columns:
        op.add_column("shipments", sa.Column("attempt_no", sa.Integer(), nullable=True))
    if "attempted_at" not in shipment_columns:
        op.add_column(
            "shipments", sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=True)
        )
    if "assigned_operator" not in shipment_columns:
        op.add_column(
            "shipments", sa.Column("assigned_operator", sa.String(length=100), nullable=True)
        )

    if "integration_states" not in inspector.get_table_names():
        op.create_table(
            "integration_states",
            sa.Column("name", sa.String(length=80), nullable=False),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.String(length=200), nullable=True),
            sa.Column("detail", sa.JSON(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("name"),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "integration_states" in inspector.get_table_names():
        op.drop_table("integration_states")
    shipment_columns = {column["name"] for column in inspector.get_columns("shipments")}
    with op.batch_alter_table("shipments", schema=None) as batch_op:
        for column in ("assigned_operator", "attempted_at", "attempt_no"):
            if column in shipment_columns:
                batch_op.drop_column(column)
