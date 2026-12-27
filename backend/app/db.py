import json
from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import settings
from app.security import decrypt_secret, encrypt_secret


class Base(DeclarativeBase):
    pass


database_url = make_url(settings.database_url)
if database_url.drivername == "postgresql+psycopg" and database_url.port == 6543:
    # The transaction pooler owns connection reuse. Releasing clients promptly keeps
    # idle function instances from consuming Supavisor slots or prepared statements.
    engine = create_engine(
        database_url,
        poolclass=NullPool,
        connect_args={"prepare_threshold": None, "connect_timeout": 8},
    )
else:
    connect_args = {"check_same_thread": False} if database_url.drivername == "sqlite" else {}
    engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def initialize_database(bind=engine) -> None:
    Base.metadata.create_all(bind=bind)
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    with bind.begin() as connection:
        if "shipments" in tables:
            columns = {column["name"] for column in inspector.get_columns("shipments")}
            if "customer_key_hash" not in columns:
                connection.execute(
                    text("ALTER TABLE shipments ADD COLUMN customer_key_hash VARCHAR(64)")
                )

        if "messages" in tables:
            columns = {column["name"] for column in inspector.get_columns("messages")}
            if "text_ciphertext" not in columns:
                connection.execute(text("ALTER TABLE messages ADD COLUMN text_ciphertext TEXT"))
            rows = (
                connection.execute(
                    text(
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
                    text(
                        "UPDATE messages SET text_ciphertext = :ciphertext, "
                        "text = '[LEGACY MESSAGE REDACTED]' WHERE id = :message_id"
                    ),
                    {
                        "ciphertext": encrypt_secret(str(row["text"])),
                        "message_id": row["id"],
                    },
                )

        _encrypt_legacy_json(connection, tables, "conversations", "id", "pending_action")
        _encrypt_legacy_json(connection, tables, "action_records", "id", "payload")
        _encrypt_legacy_json(connection, tables, "action_records", "id", "response")


def _encrypt_legacy_json(connection, tables: set[str], table: str, key: str, column: str) -> None:
    if table not in tables:
        return
    rows = (
        connection.execute(text(f"SELECT {key}, {column} FROM {table} WHERE {column} IS NOT NULL"))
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
            text(f"UPDATE {table} SET {assignment} WHERE {key} = :row_key"),
            {"encrypted": encrypted, "row_key": row[key]},
        )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
