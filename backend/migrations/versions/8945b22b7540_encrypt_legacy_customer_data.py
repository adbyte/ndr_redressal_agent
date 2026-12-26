"""encrypt legacy customer data

Revision ID: 8945b22b7540
Revises: 0bb97becc396
Create Date: 2026-12-22 14:55:42.146826

"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.security import decrypt_secret, encrypt_secret

# revision identifiers, used by Alembic.
revision: str = "8945b22b7540"
down_revision: str | Sequence[str] | None = "0bb97becc396"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if "customer_key_hash" not in {column["name"] for column in inspector.get_columns("shipments")}:
        op.add_column("shipments", sa.Column("customer_key_hash", sa.String(length=64)))

    if "text_ciphertext" not in {column["name"] for column in inspector.get_columns("messages")}:
        op.add_column("messages", sa.Column("text_ciphertext", sa.Text(), nullable=True))

    if "customer_suppressions" not in inspector.get_table_names():
        op.create_table(
            "customer_suppressions",
            sa.Column("customer_key_hash", sa.String(length=64), nullable=False),
            sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("customer_key_hash"),
        )

    index_names = {index["name"] for index in inspector.get_indexes("shipments") if index["name"]}
    if "ix_shipments_customer_key_hash" not in index_names:
        op.create_index(
            "ix_shipments_customer_key_hash",
            "shipments",
            ["customer_key_hash"],
            unique=False,
        )

    _encrypt_legacy_messages(connection)
    _encrypt_legacy_json(connection, "conversations", "id", "pending_action")
    _encrypt_legacy_json(connection, "action_records", "id", "payload")
    _encrypt_legacy_json(connection, "action_records", "id", "response")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is intentionally irreversible to prevent restoring plaintext customer data."
    )


def _encrypt_legacy_messages(connection) -> None:
    rows = (
        connection.execute(
            sa.text(
                "SELECT id, text FROM messages "
                "WHERE text IS NOT NULL AND text_ciphertext IS NULL "
                "AND text != '[LEGACY MESSAGE REDACTED]'"
            )
        )
        .mappings()
        .all()
    )
    for row in rows:
        connection.execute(
            sa.text(
                "UPDATE messages SET text_ciphertext = :ciphertext, "
                "text = '[LEGACY MESSAGE REDACTED]' WHERE id = :message_id"
            ),
            {
                "ciphertext": encrypt_secret(str(row["text"])),
                "message_id": row["id"],
            },
        )


def _encrypt_legacy_json(connection, table: str, key: str, column: str) -> None:
    tables = set(sa.inspect(connection).get_table_names())
    if table not in tables:
        return
    rows = (
        connection.execute(
            sa.text(f"SELECT {key}, {column} FROM {table} WHERE {column} IS NOT NULL")
        )
        .mappings()
        .all()
    )
    for row in rows:
        value = row[column]
        parsed = json.loads(value) if isinstance(value, str) else value
        if isinstance(parsed, dict) and set(parsed) == {"__encrypted_json__"}:
            json.loads(decrypt_secret(parsed["__encrypted_json__"]))
            continue

        encrypted = json.dumps(
            {
                "__encrypted_json__": encrypt_secret(
                    json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
                )
            },
            ensure_ascii=False,
        )
        assignment = f"{column} = :encrypted"
        if connection.dialect.name == "postgresql":
            assignment = f"{column} = CAST(:encrypted AS JSON)"
        connection.execute(
            sa.text(f"UPDATE {table} SET {assignment} WHERE {key} = :row_key"),
            {"encrypted": encrypted, "row_key": row[key]},
        )
