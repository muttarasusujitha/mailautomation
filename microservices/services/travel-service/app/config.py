from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "travel-service"
    INTERNAL_SERVICE_TOKEN: str = ""
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    AMADEUS_CLIENT_ID: str = ""
    AMADEUS_CLIENT_SECRET: str = ""
    AMADEUS_API_BASE_URL: str = "https://test.api.amadeus.com"
    PHONEPE_MERCHANT_ID: str = ""
    PHONEPE_SALT_KEY: str = ""
    PHONEPE_SALT_INDEX: str = "1"
    PHONEPE_BASE_URL: str = "https://api-preprod.phonepe.com/apis/pg-sandbox"

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
