from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "trainer-matching-service"
    PORT: int = 8023
    INTERNAL_SERVICE_TOKEN: str = ""
    CLIENT_REQUIREMENTS_SERVICE_URL: str = "http://client-requirements-service:8018"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
