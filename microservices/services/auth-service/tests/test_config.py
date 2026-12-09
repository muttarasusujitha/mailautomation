import pytest

from app.config import Settings


@pytest.mark.parametrize("secret", ["change-me", "short-secret"])
def test_production_rejects_missing_or_short_secret(secret):
    with pytest.raises(ValueError, match="Production requires SECRET_KEY"):
        Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=secret)


def test_production_accepts_random_256_bit_secret():
    settings = Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY="a" * 64)

    assert settings.ENVIRONMENT == "production"


def test_development_keeps_local_default_secret():
    settings = Settings(_env_file=None, ENVIRONMENT="development", SECRET_KEY="change-me")

    assert settings.SECRET_KEY == "change-me"
