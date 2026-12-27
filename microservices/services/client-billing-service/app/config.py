from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "client-billing-service"
    PORT: int = 8025
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    INTERNAL_SERVICE_TOKEN: str = ""
    AUTH_SERVICE_URL: str = "http://auth-service:8008"
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
