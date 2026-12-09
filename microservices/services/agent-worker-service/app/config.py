from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings


SUPPORTED_AGENT_ROLES = {
    "client_requirement_agent",
    "trainer_matching_agent",
    "outreach_agent",
    "commercial_agent",
    "interview_scheduling_agent",
    "exception_review_agent",
    "curriculum_toc_agent",
    "resume_evidence_agent",
    "travel_logistics_agent",
    "payment_control_agent",
}


class Settings(BaseSettings):
    SERVICE_NAME: str = "agent-worker-service"
    HOST: str = "0.0.0.0"
    PORT: int = 8010
    AGENT_ROLE: str = ""
    MONGODB_URL: str = "mongodb://127.0.0.1:27017"
    MONGODB_DB_NAME: str = "trainersync"
    INTERNAL_SERVICE_TOKEN: str = ""
    INTELLIGENCE_SERVICE_URL: str = "http://intelligence-service:8005"
    SCHEDULER_SERVICE_URL: str = "http://scheduler-service:8007"
    CORE_API_URL: str = "http://core-api:8001"

    @field_validator("AGENT_ROLE")
    @classmethod
    def validate_agent_role(cls, role: str) -> str:
        if role not in SUPPORTED_AGENT_ROLES:
            raise ValueError("AGENT_ROLE must name one supported agent role")
        return role

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
