from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    SERVICE_NAME: str = "auth-service"
    HOST: str = "0.0.0.0"
    PORT: int = 8008
    DEBUG: bool = False
    ENVIRONMENT: str = "development"

    model_config = SettingsConfigDict(env_file=".env", extra="allow")

    MONGODB_URL: str = "mongodb://127.0.0.1:27017"
    MONGODB_DB_NAME: str = "trainersync"
    AUTH_MONGODB_URL: str = ""
    AUTH_MONGODB_DB_NAME: str = "trainersync_auth"
    INTERNAL_SERVICE_TOKEN: str = ""
    REDIS_URL: str = "redis://127.0.0.1:6379"
    SECRET_KEY: str = "change-me"
    ALLOWED_ORIGINS: str = "http://localhost:5174,http://127.0.0.1:5174,http://0.0.0.0:5174,http://*:5174,https://localhost:3000"
    LINKEDIN_CLIENT_ID: str = ""
    LINKEDIN_CLIENT_SECRET: str = ""
    LINKEDIN_REDIRECT_URI: str = ""
    GOOGLE_CLIENT_ID: str = ""
    FRONTEND_URL: str = "http://localhost:5174"
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    AUTH_COOKIE_SECURE: bool = True
    AUTH_SESSION_HOURS: int = 12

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

    @model_validator(mode="after")
    def require_production_secret(self):
        if self.ENVIRONMENT.strip().lower() == "production":
            if self.SECRET_KEY == "change-me" or len(self.SECRET_KEY.encode("utf-8")) < 32:
                raise ValueError("Production requires SECRET_KEY to be at least 32 bytes and not the development default")
        return self

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

@lru_cache()
def get_settings() -> Settings:
    return Settings()
