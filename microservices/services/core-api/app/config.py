from pydantic import field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "core-api"
    HOST: str = "0.0.0.0"
    PORT: int = 8001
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

    REDIS_URL: str = "redis://127.0.0.1:6379"
    SCHEDULER_SERVICE_URL: str = "http://scheduler-service:8007"
    PURCHASE_ORDER_SERVICE_URL: str = "http://purchase-order-service:8013"
    INVOICE_SERVICE_URL: str = "http://invoice-service:8014"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    AUTOMATION_SERVICE_URL: str = "http://automation-service:8021"
    JOURNEY_SERVICE_URL: str = "http://journey-service:8022"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    RESUME_EVIDENCE_SERVICE_URL: str = "http://resume-evidence-service:8019"
    LINKEDIN_SERVICE_URL: str = "http://linkedin-service:8005"
    CLIENT_BILLING_SERVICE_URL: str = "http://client-billing-service:8025"
    LEARNING_SERVICE_URL: str = "http://learning-service:8015"
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8003"
    INTELLIGENCE_SERVICE_URL: str = "http://intelligence-service:8005"
    COST_LEDGER_SERVICE_URL: str = "http://cost-ledger-service:8026"
    AUTH_SERVICE_URL: str = "http://auth-service:8008"
    INTERNAL_SERVICE_TOKEN: str = ""
    AGENT_ROLE: str = ""
    CORE_API_URL: str = "http://core-api:8001"
    SECRET_KEY: str = "change-me-in-production"
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""

    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,http://0.0.0.0:5174,http://*:5174,https://localhost:3000,https://localhost:8080"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
