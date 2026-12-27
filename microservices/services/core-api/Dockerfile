FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy shared library first (for caching)
COPY microservices/shared /app/shared

COPY microservices/services/core-api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/core-api/app/__init__.py ./app/__init__.py
COPY microservices/services/core-api/app/config.py ./app/config.py
COPY microservices/services/core-api/app/main.py ./app/main.py
COPY microservices/services/core-api/app/clients ./app/clients
COPY microservices/services/core-api/app/routes/__init__.py ./app/routes/__init__.py
COPY microservices/services/core-api/app/routes/client_pipeline.py ./app/routes/client_pipeline.py
COPY microservices/services/core-api/app/routes/client_portal.py ./app/routes/client_portal.py
COPY microservices/services/core-api/app/routes/dashboard.py ./app/routes/dashboard.py
COPY microservices/services/core-api/app/routes/logs.py ./app/routes/logs.py
COPY microservices/services/core-api/app/routes/stats.py ./app/routes/stats.py

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8001/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
