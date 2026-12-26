import json

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect, text

from app.config import settings
from app.db import initialize_database
from app.models import Base
from app.security import decrypt_secret


def test_initialize_database_adds_opt_out_hash_to_existing_shipments_table():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE shipments (awb VARCHAR(64) PRIMARY KEY)"))

        assert "shipments" in Base.metadata.tables
        initialize_database(engine)

        columns = {column["name"] for column in inspect(engine).get_columns("shipments")}
        assert "customer_key_hash" in columns
    finally:
        engine.dispose()


def test_initialize_database_encrypts_legacy_conversation_data(monkeypatch):
    monkeypatch.setattr(settings, "app_encryption_key", Fernet.generate_key().decode())
    engine = create_engine("sqlite://")
    pending = {"type": "address_update", "line1": "Flat 1 Test Apartments", "pincode": "411001"}
    action_payload = {"line1": pending["line1"], "pincode": pending["pincode"]}
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE shipments (awb VARCHAR(64) PRIMARY KEY)"))
            connection.execute(
                text("CREATE TABLE conversations (id VARCHAR(36) PRIMARY KEY, pending_action JSON)")
            )
            connection.execute(text("CREATE TABLE messages (id INTEGER PRIMARY KEY, text TEXT)"))
            connection.execute(
                text(
                    "CREATE TABLE action_records (id INTEGER PRIMARY KEY, payload JSON, response JSON)"
                )
            )
            connection.execute(text("INSERT INTO shipments (awb) VALUES ('legacy-awb')"))
            connection.execute(
                text(
                    "INSERT INTO conversations (id, pending_action) VALUES ('legacy-conv', :value)"
                ),
                {"value": json.dumps(pending)},
            )
            connection.execute(
                text("INSERT INTO messages (id, text) VALUES (1, :value)"),
                {"value": "Flat 1 Test Apartments 411001"},
            )
            connection.execute(
                text(
                    "INSERT INTO action_records (id, payload, response) VALUES (1, :payload, NULL)"
                ),
                {"payload": json.dumps(action_payload)},
            )

        initialize_database(engine)

        with engine.connect() as connection:
            message = (
                connection.execute(text("SELECT text, text_ciphertext FROM messages WHERE id = 1"))
                .mappings()
                .one()
            )
            stored_pending = json.loads(
                connection.execute(
                    text("SELECT pending_action FROM conversations WHERE id = 'legacy-conv'")
                ).scalar_one()
            )
            stored_payload = json.loads(
                connection.execute(
                    text("SELECT payload FROM action_records WHERE id = 1")
                ).scalar_one()
            )
        assert message["text"] == "[LEGACY MESSAGE REDACTED]"
        assert "411001" not in message["text_ciphertext"]
        assert decrypt_secret(message["text_ciphertext"]) == "Flat 1 Test Apartments 411001"
        assert "411001" not in str(stored_pending)
        assert json.loads(decrypt_secret(stored_pending["__encrypted_json__"])) == pending
        assert "411001" not in str(stored_payload)
        assert json.loads(decrypt_secret(stored_payload["__encrypted_json__"])) == action_payload
    finally:
        engine.dispose()
