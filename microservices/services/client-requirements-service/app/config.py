from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SERVICE_NAME: str = "client-requirements-service"
    PORT: int = 8018
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "trainersync"
    INTERNAL_SERVICE_TOKEN: str = ""
    TRAINER_SERVICE_URL: str = "http://trainer-service:8004"
    TRAINER_MATCHING_SERVICE_URL: str = "http://trainer-matching-service:8023"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8003"
    PURCHASE_ORDER_SERVICE_URL: str = "http://purchase-order-service:8013"
    INVOICE_SERVICE_URL: str = "http://invoice-service:8014"

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
