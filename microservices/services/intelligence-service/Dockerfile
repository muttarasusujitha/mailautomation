FROM python:3.11-slim
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates zstd \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL https://ollama.com/install.sh | sh
COPY microservices/shared /app/shared
COPY microservices/services/intelligence-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/intelligence-service/app/__init__.py ./app/__init__.py
COPY microservices/services/intelligence-service/app/config.py ./app/config.py
COPY microservices/services/intelligence-service/app/main.py ./app/main.py
COPY microservices/services/intelligence-service/app/routes/__init__.py ./app/routes/__init__.py
COPY microservices/services/intelligence-service/app/routes/ai.py ./app/routes/ai.py
COPY microservices/services/intelligence-service/app/routes/assistant.py ./app/routes/assistant.py
COPY microservices/services/intelligence-service/app/routes/categorisation.py ./app/routes/categorisation.py
COPY microservices/services/intelligence-service/app/routes/client_intelligence.py ./app/routes/client_intelligence.py
COPY microservices/services/intelligence-service/app/routes/contact_finder.py ./app/routes/contact_finder.py
COPY microservices/services/intelligence-service/app/routes/free_search.py ./app/routes/free_search.py
COPY microservices/services/intelligence-service/app/routes/internal.py ./app/routes/internal.py
COPY microservices/services/intelligence-service/app/clients/tavily.py ./app/clients/tavily.py
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8005
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8005/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8005"]
