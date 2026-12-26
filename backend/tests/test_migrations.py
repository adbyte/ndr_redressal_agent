import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect, text

from app.config import settings
from app.db import Base
from app.security import decrypt_secret
from scripts.migrate_db import migrate_database

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _database_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def test_fresh_database_is_created_by_alembic(tmp_path, monkeypatch):
    database_url = _database_url(tmp_path / "fresh.db")
    monkeypatch.setattr(settings, "database_url", database_url)

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "head")
    command.check(config)

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert set(Base.metadata.tables).issubset(inspector.get_table_names())
        assert "text_ciphertext" in {column["name"] for column in inspector.get_columns("messages")}
        with engine.connect() as connection:
            assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    finally:
        engine.dispose()


def test_existing_database_is_adopted_and_legacy_pii_encrypted(tmp_path, monkeypatch):
    database_url = _database_url(tmp_path / "existing.db")
    monkeypatch.setattr(settings, "database_url", database_url)
    monkeypatch.setattr(settings, "app_encryption_key", Fernet.generate_key().decode())
    engine = create_engine(database_url)
    timestamp = datetime.now(UTC).isoformat()
    pending = {"type": "address_update", "line1": "42 Example Street", "pincode": "411001"}
    payload = {"line1": pending["line1"], "pincode": pending["pincode"]}

    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as connection:
            connection.execute(text("DROP INDEX ix_shipments_customer_key_hash"))
            connection.execute(text("ALTER TABLE shipments DROP COLUMN customer_key_hash"))
            connection.execute(text("ALTER TABLE messages DROP COLUMN text_ciphertext"))
            connection.execute(text("ALTER TABLE conversations DROP COLUMN clarification_attempts"))
            connection.execute(text("DROP TABLE customer_suppressions"))
            connection.execute(
                text(
                    "INSERT INTO shipments "
                    "(awb, brand, reason_code, city, language, status, created_at, updated_at) "
                    "VALUES ('legacy-awb', 'Test', 'CUSTOMER_NOT_REACHABLE', 'Pune', "
                    "'en', 'open', :timestamp, :timestamp)"
                ),
                {"timestamp": timestamp},
            )
            connection.execute(
                text(
                    "INSERT INTO conversations "
                    "(id, awb, language, status, phase, pending_action, reminder_count, "
                    "human_takeover, opted_out, created_at) "
                    "VALUES ('legacy-conversation', 'legacy-awb', 'en', 'active', "
                    "'collecting', :pending, 0, 0, 0, :timestamp)"
                ),
                {"pending": json.dumps(pending), "timestamp": timestamp},
            )
            connection.execute(
                text(
                    "INSERT INTO messages "
                    "(conversation_id, role, actor, text, created_at) "
                    "VALUES ('legacy-conversation', 'customer', 'customer', :message, :timestamp)"
                ),
                {"message": "Call me at 9876543210", "timestamp": timestamp},
            )
            connection.execute(
                text(
                    "INSERT INTO action_records "
                    "(idempotency_key, awb, conversation_id, action_type, status, payload, created_at) "
                    "VALUES ('legacy-key', 'legacy-awb', 'legacy-conversation', "
                    "'address_update', 'pending', :payload, :timestamp)"
                ),
                {"payload": json.dumps(payload), "timestamp": timestamp},
            )

        migrate_database()

        with engine.connect() as connection:
            inspector = inspect(connection)
            table_names = set(inspector.get_table_names())
            shipment_columns = {column["name"] for column in inspector.get_columns("shipments")}
            conversation_columns = {
                column["name"] for column in inspector.get_columns("conversations")
            }
            message = (
                connection.execute(text("SELECT text, text_ciphertext FROM messages"))
                .mappings()
                .one()
            )
            clarification_attempts = connection.execute(
                text("SELECT clarification_attempts FROM conversations")
            ).scalar_one()
            stored_pending = json.loads(
                connection.execute(text("SELECT pending_action FROM conversations")).scalar_one()
            )
            stored_payload = json.loads(
                connection.execute(text("SELECT payload FROM action_records")).scalar_one()
            )
            version = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()

        assert message["text"] == "[LEGACY MESSAGE REDACTED]"
        assert "9876543210" not in message["text_ciphertext"]
        assert decrypt_secret(message["text_ciphertext"]) == "Call me at 9876543210"
        assert "411001" not in str(stored_pending)
        assert json.loads(decrypt_secret(stored_pending["__encrypted_json__"])) == pending
        assert "411001" not in str(stored_payload)
        assert json.loads(decrypt_secret(stored_payload["__encrypted_json__"])) == payload
        assert version
        assert "customer_suppressions" in table_names
        assert "customer_key_hash" in shipment_columns
        assert "clarification_attempts" in conversation_columns
        assert clarification_attempts == 0
    finally:
        engine.dispose()


def test_legacy_encryption_migration_requires_key_and_can_be_retried(tmp_path, monkeypatch):
    database_url = _database_url(tmp_path / "key-required.db")
    monkeypatch.setattr(settings, "database_url", database_url)
    monkeypatch.setattr(settings, "app_encryption_key", None)
    engine = create_engine(database_url)

    try:
        Base.metadata.create_all(bind=engine)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO messages "
                    "(conversation_id, role, actor, text, created_at) "
                    "VALUES ('legacy-conversation', 'customer', 'customer', "
                    "'Sensitive customer message', :timestamp)"
                ),
                {"timestamp": datetime.now(UTC).isoformat()},
            )

        with pytest.raises(RuntimeError, match="APP_ENCRYPTION_KEY"):
            migrate_database()

        monkeypatch.setattr(settings, "app_encryption_key", Fernet.generate_key().decode())
        migrate_database()

        with engine.connect() as connection:
            message = (
                connection.execute(text("SELECT text, text_ciphertext FROM messages"))
                .mappings()
                .one()
            )
        assert message["text"] == "[LEGACY MESSAGE REDACTED]"
        assert message["text_ciphertext"]
    finally:
        engine.dispose()
