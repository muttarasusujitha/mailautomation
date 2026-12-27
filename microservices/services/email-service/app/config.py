import os
from pydantic import field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import List


PLACEHOLDER_EMAILS = {
    "your-gmail@gmail.com",
    "your-gmail-address@gmail.com",
    "your-email@gmail.com",
    "yourname@example.com",
    "your-email@example.com",
    "email@example.com",
    "test@example.com",
    "your@email.com",
}


def _normalize_email_value(value: str) -> str:
    raw = str(value or "").strip()
    if raw.lower().startswith("mailto:"):
        raw = raw[7:]
    raw = raw.split("?", 1)[0].strip()
    lowered = raw.lower()
    if lowered in PLACEHOLDER_EMAILS or lowered.startswith("your-"):
        return ""
    return raw


class Settings(BaseSettings):
    SERVICE_NAME: str = "email-service"
    HOST: str = "0.0.0.0"
    PORT: int = 8002
    DEBUG: bool = False

    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    REDIS_URL: str = "redis://127.0.0.1:6379"
    S3_REGION: str = "ap-southeast-2"
    MARKDOWN_S3_BUCKET: str = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
    MARKDOWN_S3_PREFIX: str = "markdown"

    # Gmail / SMTP
    GMAIL_USER: str = ""
    GMAIL_APP_PASSWORD: str = ""
    GMAIL_PASS: str = ""          # alias
    GMAIL_FALLBACK_USER: str = ""
    GMAIL_FALLBACK_APP_PASSWORD: str = ""
    GMAIL_FALLBACK_PASS: str = ""
    GMAIL_FALLBACK_FROM_NAME: str = ""
    GMAIL_FALLBACK_FROM_EMAIL: str = "sujithaofficial585@gmail.com"
    FROM_NAME: str = "Clahan Technologies"
    FROM_EMAIL: str = "sujithaofficial585@gmail.com"
    GOOGLE_TOKEN_FILE: str = "config/token.json"
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""
    GOOGLE_REDIRECT_URI_LOCAL: str = ""
    GOOGLE_CALENDAR_ID: str = "primary"
    GOOGLE_CALENDAR_TIMEZONE: str = "Asia/Kolkata"
    GMAIL_PUBSUB_TOPIC: str = ""
    FRONTEND_URL: str = "https://localhost:5173"
    CORE_API_URL: str = "http://core-api:8001"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    CURRICULUM_SERVICE_URL: str = "http://curriculum-service:8011"
    LAB_COST_SERVICE_URL: str = "http://lab-cost-service:8012"
    PURCHASE_ORDER_SERVICE_URL: str = "http://purchase-order-service:8013"
    INVOICE_SERVICE_URL: str = "http://invoice-service:8014"
    REVIEW_QUEUE_SERVICE_URL: str = "http://human-review-service:8024"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8003"
    AUTH_SERVICE_URL: str = "http://auth-service:8008"
    INTERNAL_SERVICE_TOKEN: str = ""

    @field_validator("FROM_EMAIL", mode="before")
    @classmethod
    def normalize_from_email(cls, value: str) -> str:
        return _normalize_email_value(value)

    @field_validator("GMAIL_USER", mode="before")
    @classmethod
    def normalize_gmail_user(cls, value: str) -> str:
        return _normalize_email_value(value)

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug(cls, value: str) -> bool:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "0", "false", "no", "n", "off"}:
                return False
            if normalized in {"1", "true", "yes", "y", "on", "debug"}:
                return True
        return value

    # SMTP overrides
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    IMAP_HOST: str = "imap.gmail.com"
    IMAP_PORT: int = 993
    STYLE_IMAP_HOST: str = ""
    STYLE_IMAP_PORT: int = 993
    STYLE_IMAP_USER: str = ""
    STYLE_IMAP_PASSWORD: str = ""
    STYLE_IMAP_FOLDER: str = "INBOX.Sent"

    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "z-ai/glm-5.2[im]"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-5.5"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    AIMLAPI_API_KEY: str = ""
    AIMLAPI_BASE_URL: str = "https://api.aimlapi.com/v1"
    AIMLAPI_MODEL: str = ""
    XAI_API_KEY: str = ""
    XAI_MODEL: str = "grok-4.7"
    BEDROCK_REGION: str = "eu-north-1"
    BEDROCK_MODEL_ID: str = "global.openai.gpt-6-luna"
    CLOUDFLARE_ACCOUNT_ID: str = ""
    CLOUDFLARE_API_TOKEN: str = ""
    CLOUDFLARE_MODEL: str = "@cf/meta/llama-3.1-8b-instruct-fp8-fast"
    CLOUDFLARE_DAILY_REQUEST_LIMIT: int = 20
    CLOUDFLARE_MAX_OUTPUT_TOKENS: int = 1000
    AI_PROVIDER: str = "ollama"
    AWS_REGION: str = "ap-southeast-2"
    OLLAMA_URL: str = "http://localhost:11434/api/generate"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_EMAIL_TIMEOUT_SECONDS: int = 300
    # Per-call timeout for hosted LLM providers (OpenAI-compatible, Bedrock,
    # Anthropic, Gemini); each client also retries at most once.
    LLM_TIMEOUT_SECONDS: int = 60
    USE_OPENAI_FOR_EMAILS: bool = False
    USE_LLM_FOR_EMAILS: bool = False
    # Auto-send is opt-in. The LLM can draft email text, but application rules
    # must still approve the action before Gmail is called.
    AUTO_SEND_ENABLED: bool = False
    AUTO_SEND_CONFIDENCE_THRESHOLD: float = 0.85
    AUTO_SEND_RISK_KEYWORDS: str = (
        "payment,payout,refund,charge,transfer,wire,upi,bank account"
    )
    # Optional ISO-8601 boundary used after an inbox reset. Messages received
    # before this moment are ignored and cannot recreate old requirements.
    INBOX_PROCESS_AFTER: str = ""
    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,https://localhost:3000"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    @property
    def effective_gmail_pass(self) -> str:
        return (self.GMAIL_APP_PASSWORD or self.GMAIL_PASS).replace(" ", "")

    @property
    def effective_gmail_fallback_pass(self) -> str:
        return (self.GMAIL_FALLBACK_APP_PASSWORD or self.GMAIL_FALLBACK_PASS).replace(" ", "")

    class Config:
        env_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        env_file = os.path.join(env_dir, ".env")
        env_file_encoding = "utf-8"
        extra = "allow"
        case_sensitive = False


@lru_cache()
def get_settings() -> Settings:
    return Settings()
