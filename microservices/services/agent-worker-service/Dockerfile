FROM python:3.11-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY microservices/shared /app/shared
COPY microservices/services/agent-worker-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY microservices/services/agent-worker-service/app ./app
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD curl -f http://localhost:8010/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
