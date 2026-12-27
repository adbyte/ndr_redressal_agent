import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / ".env.local"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if match:
            os.environ.setdefault(match.group(1), match.group(2).strip("\"'"))


BrandTone = Literal["standard", "warm"]
BrandLanguage = Literal["en", "hi", "ta", "hinglish"]
BrandAction = Literal["reattempt", "address_update", "prepaid", "rto"]


class BrandPolicy(BaseModel):
    model_config = {"extra": "forbid"}
    tone: BrandTone = "standard"
    languages: set[BrandLanguage] = Field(default={"en", "hi", "ta", "hinglish"}, min_length=1)
    actions: set[BrandAction] = {
        "reattempt",
        "address_update",
        "prepaid",
        "rto",
    }


class BrandPolicyUpdate(BrandPolicy):
    tone: BrandTone = Field()
    languages: set[BrandLanguage] = Field(min_length=1)
    actions: set[BrandAction] = Field()


class Settings(BaseSettings):
    brand_policies: dict[str, BrandPolicy] = {}
    model_config = SettingsConfigDict(extra="ignore")

    app_name: str = "Dellivery NDR Recovery"
    app_env: str = "local"
    database_url: str = f"sqlite:///{ROOT_DIR / 'dellivery.db'}"
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str | None = None
    tms_timeout_seconds: float = 15.0
    tms_max_requests_per_minute: int = 24
    tms_max_retries: int = 3
    app_encryption_key: str | None = None
    ops_api_token: str | None = None
    scheduler_token: str | None = None
    eval_api_enabled: bool = False
    evaluator_enabled: bool = False
    webhook_secret: str | None = None
    tms_webhook_secret: str | None = None
    reminder_delay_seconds: int = 1800
    poll_interval_seconds: int = 300
    inprocess_workers: bool = True
    frontend_origin: str = "http://localhost:3000"
    default_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    llm_provider: str = "deterministic"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str | None = None
    ollama_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    llm_min_confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    llm_max_output_tokens: int = Field(default=512, ge=64, le=4096)
    llm_max_clarification_attempts: int = Field(default=2, ge=1, le=10)
    ai_cost_per_conversation_inr: float | None = None
    messaging_cost_per_message_inr: float | None = None
    hosting_cost_per_month_inr: float | None = None
    tms_cost_per_request_inr: float | None = None
    human_review_cost_per_conversation_inr: float | None = None
    retry_cost_per_action_inr: float | None = None
    cost_review_benchmark_inr: float = 10.0
    ops_rate_limit_per_minute: int = 120
    webhook_enabled: bool = True

    @property
    def eval_enabled(self) -> bool:
        return bool(self.evaluator_enabled or self.eval_api_enabled)

    @property
    def effective_webhook_secret(self) -> str | None:
        return self.webhook_secret or self.tms_webhook_secret


settings = Settings()
