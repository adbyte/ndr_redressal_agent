from pathlib import Path
import os
import re

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / ".env.local"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if match:
            os.environ.setdefault(match.group(1), match.group(2).strip("\"'"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_name: str = "Dellivery NDR Recovery"
    database_url: str = f"sqlite:///{ROOT_DIR / 'dellivery.db'}"
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str | None = None
    app_encryption_key: str | None = None
    ops_api_token: str | None = None
    eval_api_enabled: bool = False
    reminder_delay_seconds: int = 1800
    poll_interval_seconds: int = 300
    frontend_origin: str = "http://localhost:3000"
    ai_cost_per_conversation_inr: float | None = None


settings = Settings()
