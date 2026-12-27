from pydantic import field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "notification-service"
    HOST: str = "0.0.0.0"
    PORT: int = 8003
    DEBUG: bool = False

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug(cls, value):
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "0", "false", "no", "n", "off"}:
                return False
            if normalized in {"1", "true", "yes", "y", "on", "debug"}:
                return True
        return value

    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    REDIS_URL: str = "redis://127.0.0.1:6379"
    INTERNAL_SERVICE_TOKEN: str = ""
    AUTH_SERVICE_URL: str = "http://auth-service:8008"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"

    # Twilio
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_WEBHOOK_BASE_URL: str = ""
    TWILIO_WHATSAPP_FROM: str = ""

    # AiSensy
    AISENSY_API_KEY: str = ""
    AISENSY_CAMPAIGN_NAME: str = ""
    AISENSY_SOURCE: str = "TrainerSync"
    AISENSY_TEMPLATE_PARAM_FIELDS: str = "message"
    AISENSY_TAGS: str = "trainersync"

    # Meta / WhatsApp Cloud API
    META_WHATSAPP_PHONE_NUMBER_ID: str = ""
    META_WHATSAPP_ACCESS_TOKEN: str = ""
    META_WHATSAPP_TEMPLATE_NAME: str = ""
    META_WHATSAPP_GROUP_INVITE_TEMPLATE_NAME: str = ""
    META_WHATSAPP_LANGUAGE_CODE: str = "en_US"
    META_GRAPH_API_VERSION: str = "v23.0"
    META_WEBHOOK_VERIFY_TOKEN: str = ""
    META_APP_SECRET: str = ""

    # Teams
    TEAMS_WEBHOOK_URL: str = ""
    FRONTEND_URL: str = "https://localhost:3000"

    WHATSAPP_PROVIDER: str = "twilio"
    VENDOR_WHATSAPP_NUMBER: str = ""
    DEFAULT_COUNTRY_CODE: str = "+91"

    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,https://localhost:3000"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
