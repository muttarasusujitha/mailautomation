from functools import lru_cache

from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    EMAIL_SERVICE_URL: str = "http://email-service:8002"
    INTERNAL_SERVICE_TOKEN: str = ""
    MEET_BOT_ENABLED: bool = False
    MEET_BOT_PROFILE_PATH: str = "/data/chrome-profile"
    MEET_BOT_JOIN_MINUTES_BEFORE: int = 3
    MEET_BOT_DEFAULT_DURATION_MINUTES: int = 60
    MEET_BOT_LEAVE_MINUTES_AFTER: int = 10
    MEET_BOT_AUTO_ADMIT: bool = False
    MEET_BOT_HEADLESS: bool = False
    MEET_BOT_POLL_SECONDS: int = 20
    MEET_BOT_HEALTH_PORT: int = 8010
    MEET_BOT_ALLOWED_HOSTS: str = "meet.google.com"
    MEET_BOT_MAX_ATTEMPTS: int = 3
    MEET_BOT_MAX_CONCURRENT_MEETINGS: int = Field(default=4, ge=1, le=20)
    MEET_BOT_WELCOME_ENABLED: bool = True
    MEET_BOT_VOICE: str = "en-IN-NeerjaNeural"
    MEET_BOT_VOICE_RATE: str = "-8%"
    MEET_BOT_VOICE_VOLUME: str = "-10%"
    # Name used by the coordinator greeting and Meet chat fallback. The
    # Google account itself comes from the authenticated persistent profile.
    MEET_BOT_DISPLAY_NAME: str = "Clahan Technologies"

    class Config:
        env_file = ".env"
        extra = "allow"


@lru_cache
def get_settings() -> Settings:
    return Settings()
