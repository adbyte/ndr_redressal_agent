from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.config import settings
from app.db import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "0bb97becc396"
MIGRATION_ADDITIONS = {
    "shipments": {"customer_key_hash", "attempt_no", "attempted_at", "assigned_operator"},
    "messages": {"text_ciphertext"},
    "conversations": {"clarification_attempts"},
}
POST_BASELINE_TABLES = {"customer_suppressions", "integration_states"}


def migrate_database() -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    engine_options: dict[str, Any] = {"pool_pre_ping": True}
    if settings.database_url.startswith("sqlite"):
        engine_options["connect_args"] = {"check_same_thread": False}
    bind = create_engine(settings.database_url, **engine_options)
    try:
        tables = set(inspect(bind).get_table_names())
        application_tables = set(Base.metadata.tables)
        if "alembic_version" not in tables and tables.intersection(application_tables):
            _validate_baseline_schema(bind)
            command.stamp(config, BASELINE_REVISION)

        command.upgrade(config, "head")
    finally:
        bind.dispose()


def _validate_baseline_schema(bind) -> None:
    inspector = inspect(bind)
    missing = []
    available_tables = set(inspector.get_table_names())
    for table_name, table in Base.metadata.tables.items():
        if table_name in POST_BASELINE_TABLES:
            continue
        if table_name not in available_tables:
            missing.append(f"{table_name} (table)")
            continue
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        missing.extend(
            f"{table_name}.{column.name}"
            for column in table.columns
            if column.name not in columns
            and column.name not in MIGRATION_ADDITIONS.get(table_name, set())
        )
    if missing:
        raise RuntimeError(
            "Existing database does not match the supported legacy schema; "
            "missing schema elements: " + ", ".join(missing)
        )


if __name__ == "__main__":
    migrate_database()
