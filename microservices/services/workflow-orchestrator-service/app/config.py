from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "workflow-orchestrator-service"
    PORT: int = 8020
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "workflow_orchestrator"
    INTERNAL_SERVICE_TOKEN: str = ""
    WORKFLOW_APPROVER_TOKEN: str = ""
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

    @property
    def agent_workers(self) -> dict[str, str]:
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
