from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "voice-assistant-service"
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"

    class Config:
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
