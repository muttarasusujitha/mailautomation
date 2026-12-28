from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "trainer-service"
    ENVIRONMENT: str = "development"
    HOST: str = "0.0.0.0"
    PORT: int = 8004
    DEBUG: bool = False

    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    REDIS_URL: str = "redis://127.0.0.1:6379"
    DOCUMENT_SERVICE_URL: str = "http://document-service:8006"
    RESUME_EVIDENCE_SERVICE_URL: str = "http://resume-evidence-service:8019"
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8003"
    CORE_API_URL: str = "http://core-api:8001"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    CURRICULUM_SERVICE_URL: str = "http://curriculum-service:8011"
    TRAVEL_SERVICE_URL: str = "http://travel-service:8017"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    LAB_COST_SERVICE_URL: str = "http://lab-cost-service:8012"
    PURCHASE_ORDER_SERVICE_URL: str = "http://purchase-order-service:8013"
    INVOICE_SERVICE_URL: str = "http://invoice-service:8014"
    AUTH_SERVICE_URL: str = "http://auth-service:8008"
    INTERNAL_SERVICE_TOKEN: str = ""
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    ASSESSMENT_RUNNER_URL: str = ""
    ASSESSMENT_RUNNER_TOKEN: str = ""
    CURRICULUM_S3_BUCKET: str = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
    CURRICULUM_S3_KEY: str = "toc-datasets/current.zip"
    RESUME_S3_BUCKET: str = "trainersync-prod-storage-356794254063-ap-southeast-2-an"
    RESUME_S3_PREFIX: str = "resumes"
    AWS_REGION: str = "ap-southeast-2"
    S3_REGION: str = "ap-southeast-2"

    # Live travel supplier. Keep these only in the service environment; never
    # expose them to the browser or store them in a booking task.
    AMADEUS_CLIENT_ID: str = ""
    AMADEUS_CLIENT_SECRET: str = ""
    AMADEUS_API_BASE_URL: str = "https://test.api.amadeus.com"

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
    CLOUDFLARE_MAX_OUTPUT_TOKENS: int = 5000
    ANTHROPIC_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-5.5"
    TOC_EMBEDDING_MODEL: str = "text-embedding-3-small"
    AI_PROVIDER: str = "ollama"
    OLLAMA_URL: str = "http://localhost:11434/api/generate"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_VISION_MODEL: str = ""
    OLLAMA_TOC_TIMEOUT_SECONDS: int = 300

    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,https://localhost:3000"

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

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    class Config:
        _base_env_dir = Path(__file__).resolve()
        for _ in range(6):
            if (_base_env_dir / '.env').exists() or (_base_env_dir / '.env.local').exists():
                break
            if _base_env_dir.parent == _base_env_dir:
                break
            _base_env_dir = _base_env_dir.parent

        _local_env_file = _base_env_dir / '.env.local'
        env_file = str(_local_env_file if _local_env_file.exists() else _base_env_dir / '.env')
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
