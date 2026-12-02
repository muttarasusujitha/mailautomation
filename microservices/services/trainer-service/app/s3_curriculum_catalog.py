"""Trainer-service adapter for the shared curriculum catalog reader."""

from app.config import get_settings
from shared.curriculum_catalog import load_curriculum_documents as _load_curriculum_documents


def load_curriculum_documents() -> list[tuple[str, dict]]:
    settings = get_settings()
    return _load_curriculum_documents(
        settings.CURRICULUM_S3_BUCKET,
        settings.CURRICULUM_S3_KEY,
        settings.S3_REGION,
    )
