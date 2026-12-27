from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "human-review-service"
    PORT: int = 8024
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    INTERNAL_SERVICE_TOKEN: str = ""

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
