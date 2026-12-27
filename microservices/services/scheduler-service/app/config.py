from pydantic_settings import BaseSettings
from pydantic import field_validator
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "scheduler-service"
    HOST: str = "0.0.0.0"
    PORT: int = 8007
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
    REQUIREMENT_S3_BUCKET: str = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
    REQUIREMENT_S3_PREFIX: str = "client-requirements"
    MARKDOWN_S3_BUCKET: str = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
    MARKDOWN_S3_PREFIX: str = "markdown"
    S3_REGION: str = "ap-southeast-2"

    # Redis / Celery broker
    REDIS_URL: str = "redis://127.0.0.1:6379"
    CELERY_BROKER_URL: str = "redis://127.0.0.1:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://127.0.0.1:6379/1"

    # Internal service URLs (for HTTP calls between services)
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    INTERVIEW_SERVICE_URL: str = "http://interview-service:8016"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8003"
    AUTH_SERVICE_URL: str = "http://auth-service:8008"
    CORE_API_URL: str = "http://core-api:8001"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    WORKFLOW_ORCHESTRATOR_URL: str = "http://workflow-orchestrator-service:8020"
    AGENT_CLIENT_REQUIREMENT_URL: str = "http://client-requirement-agent:8010"
    AGENT_TRAINER_MATCHING_URL: str = "http://trainer-matching-agent:8010"
    AGENT_OUTREACH_URL: str = "http://outreach-agent:8010"
    AGENT_COMMERCIAL_URL: str = "http://commercial-agent:8010"
    AGENT_INTERVIEW_SCHEDULING_URL: str = "http://interview-scheduling-agent:8010"
    AGENT_EXCEPTION_REVIEW_URL: str = "http://exception-review-agent:8010"
    AGENT_CURRICULUM_TOC_URL: str = "http://curriculum-toc-agent:8010"
    AGENT_RESUME_EVIDENCE_URL: str = "http://resume-evidence-agent:8010"
    AGENT_TRAVEL_LOGISTICS_URL: str = "http://travel-logistics-agent:8010"
    AGENT_PAYMENT_CONTROL_URL: str = "http://payment-control-agent:8010"
    INTERNAL_SERVICE_TOKEN: str = ""
    # Internal Clahan coordinator who should receive every 10-minute meeting notice.
    CLAHAN_NOTIFICATION_EMAIL: str = "sujithaofficial784@gmail.com"
    INTERVIEW_NO_SHOW_MINUTES_AFTER: int = 10

    # Reminder lead-time in hours
    INTERVIEW_REMINDER_HOURS_BEFORE: int = 1

    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,https://localhost:3000"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    @property
    def agent_services(self) -> dict:
        return {
            "client_requirement_agent": self.AGENT_CLIENT_REQUIREMENT_URL,
            "trainer_matching_agent": self.AGENT_TRAINER_MATCHING_URL,
            "outreach_agent": self.AGENT_OUTREACH_URL,
            "commercial_agent": self.AGENT_COMMERCIAL_URL,
            "interview_scheduling_agent": self.AGENT_INTERVIEW_SCHEDULING_URL,
            "exception_review_agent": self.AGENT_EXCEPTION_REVIEW_URL,
            "curriculum_toc_agent": self.AGENT_CURRICULUM_TOC_URL,
            "resume_evidence_agent": self.AGENT_RESUME_EVIDENCE_URL,
            "travel_logistics_agent": self.AGENT_TRAVEL_LOGISTICS_URL,
            "payment_control_agent": self.AGENT_PAYMENT_CONTROL_URL,
        }

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
