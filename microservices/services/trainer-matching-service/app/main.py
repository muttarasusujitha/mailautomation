from fastapi import FastAPI

from app.config import get_settings
from app.routes import matching

settings = get_settings()
app = FastAPI(
    title="Trainer Matching Service",
    description="Stateless trainer scoring and shortlist reads through owner service APIs",
    version="1.0.0",
)
app.include_router(matching.router, prefix="/api/v1/trainers", tags=["trainer-matching"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
