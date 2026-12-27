FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY microservices/services/purchase-order-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY microservices/shared /app/shared
COPY microservices/services/purchase-order-service/app/__init__.py /app/app/__init__.py
COPY microservices/services/purchase-order-service/app/domain_runtime.py /app/app/domain_runtime.py
COPY microservices/services/purchase-order-service/app/config.py /app/app/config.py
COPY microservices/services/purchase-order-service/app/routes/__init__.py /app/app/routes/__init__.py
COPY microservices/services/purchase-order-service/app/routes/purchase_orders.py /app/app/routes/purchase_orders.py
COPY microservices/services/purchase-order-service/app/clients/__init__.py /app/app/clients/__init__.py
COPY microservices/services/purchase-order-service/app/clients/workflow_context.py /app/app/clients/workflow_context.py
COPY microservices/scripts/migrate_domain_database.py /app/migrate_domain_database.py
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8013
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 CMD curl -f http://localhost:8013/health || exit 1
CMD ["uvicorn", "app.domain_runtime:app", "--host", "0.0.0.0", "--port", "8013"]
