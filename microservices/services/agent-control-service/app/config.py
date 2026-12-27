from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "agent-control-service"
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    REDIS_URL: str = "redis://redis:6379"
    INTERNAL_SERVICE_TOKEN: str = ""
    AGENT_ROLE: str = ""
    CORE_API_URL: str = "http://core-api:8001"
    INTELLIGENCE_SERVICE_URL: str = "http://intelligence-service:8005"
    SCHEDULER_SERVICE_URL: str = "http://scheduler-service:8007"
    TRAVEL_SERVICE_URL: str = "http://travel-service:8017"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    TRAINER_MATCHING_SERVICE_URL: str = "http://trainer-matching-service:8023"
    CURRICULUM_SERVICE_URL: str = "http://curriculum-service:8011"
    RESUME_EVIDENCE_SERVICE_URL: str = "http://resume-evidence-service:8019"
    EMAIL_SERVICE_URL: str = "http://email-service:8002"

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
