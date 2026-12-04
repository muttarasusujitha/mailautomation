from pydantic_settings import BaseSettings
from pydantic import field_validator
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "intelligence-service"
    ENVIRONMENT: str = "development"
    HOST: str = "0.0.0.0"
    PORT: int = 8005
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

    MONGODB_URL: str = "mongodb://127.0.0.1:27017"
    MONGODB_DB_NAME: str = "trainersync"
    REDIS_URL: str = "redis://127.0.0.1:6379"
    CURRICULUM_S3_BUCKET: str = "trainersync-toc-datasets-856114195130-eu-north-1"
    CURRICULUM_S3_KEY: str = "toc-datasets/current.zip"
    AWS_REGION: str = "eu-north-1"
    S3_REGION: str = "eu-north-1"

    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "z-ai/glm-5.2[im]"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    XAI_API_KEY: str = ""
    XAI_MODEL: str = "grok-4.7"
    BEDROCK_REGION: str = "eu-north-1"
    BEDROCK_MODEL_ID: str = "eu.amazon.nova-2-lite-v1:0"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-5.5"

    # "ollama" makes the assistant use only the local Ollama API, with no cloud fallback.
    AI_PROVIDER: str = "openai"
    # Optional Ollama HTTP API used by the assistant chat route.
    OLLAMA_URL: str = ""
    OLLAMA_MODEL: str = "qwen3:8b"

    # Local Ollama Sonnet model settings
    OLLAMA_BINARY: str = "ollama"
    OLLAMA_SONNET_MODEL: str = "claude-sonnet-4-20250514"

    # LinkedIn / search
    PROXYCURL_API_KEY: str = ""
    SERPER_API_KEY: str = ""
    TAVILY_API_KEY: str = ""
    TAVILY_API_URL: str = "https://api.tavily.dev"
    TAVILY_SEARCH_DEPTH: str = "basic"
    LINKEDIN_BOT_ENABLED: bool = False
    LINKEDIN_BOT_PROFILE_PATH: str = ""

    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,http://0.0.0.0:5174,http://*:5174,https://localhost:3000"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
