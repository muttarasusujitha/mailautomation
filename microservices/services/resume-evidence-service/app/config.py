from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "resume-evidence-service"
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    INTERNAL_SERVICE_TOKEN: str = ""
    RESUME_S3_BUCKET: str = ""
    S3_REGION: str = "ap-southeast-2"

    class Config:
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
