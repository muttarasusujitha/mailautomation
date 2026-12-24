FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY microservices/shared /app/shared
COPY microservices/services/trainer-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/trainer-service/app ./app
COPY microservices/scripts/migrate_learning_database.py /app/migrate_learning_database.py
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8004
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8004/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8004"]
