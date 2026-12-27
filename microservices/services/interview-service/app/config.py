from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "interview-service"
    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "trainersync"
    INTERNAL_SERVICE_TOKEN: str = ""
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
