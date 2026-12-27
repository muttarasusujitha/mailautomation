from pydantic import field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "document-service"
    HOST: str = "0.0.0.0"
    PORT: int = 8006
    DEBUG: bool = False

    RESUME_S3_BUCKET: str = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
    RESUME_S3_PREFIX: str = "resumes"
    RESUME_EVIDENCE_SERVICE_URL: str = "http://resume-evidence-service:8019"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    INTERNAL_SERVICE_TOKEN: str = ""
    AWS_REGION: str = "ap-southeast-2"
    S3_REGION: str = "ap-southeast-2"

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    XAI_API_KEY: str = ""
    XAI_MODEL: str = "grok-4.7"
    BEDROCK_REGION: str = "eu-north-1"
    BEDROCK_MODEL_ID: str = "eu.amazon.nova-2-lite-v1:0"
    AI_PROVIDER: str = "openai"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-5.5"

    # Max resume upload size in bytes (default 10 MB)
    MAX_UPLOAD_BYTES: int = 10_485_760

    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,https://localhost:3000"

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

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
