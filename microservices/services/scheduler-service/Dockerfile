FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY microservices/services/scheduler-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/scheduler-service/app ./app
COPY microservices/shared ./shared
COPY microservices/scripts/migrate_domain_database.py /app/migrate_domain_database.py
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8007
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8007/health || exit 1
# Default: run the FastAPI management API
# Override CMD in docker-compose for celery worker and celery beat
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8007"]
