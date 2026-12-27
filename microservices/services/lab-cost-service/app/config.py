from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "lab-cost-service"
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    INTERNAL_SERVICE_TOKEN: str = ""
    DOCUMENT_SERVICE_URL: str = "http://document-service:8006"
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    CURRICULUM_SERVICE_URL: str = "http://curriculum-service:8011"
    AI_PROVIDER: str = "ollama"
    BEDROCK_MODEL_ID: str = "global.openai.gpt-6-luna"
    OLLAMA_URL: str = "http://ollama:11434/api/generate"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_TOC_TIMEOUT_SECONDS: int = 300

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
