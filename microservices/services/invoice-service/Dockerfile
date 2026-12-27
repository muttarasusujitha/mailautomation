FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY microservices/services/invoice-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY microservices/shared /app/shared
COPY microservices/services/invoice-service/app/__init__.py /app/app/__init__.py
COPY microservices/services/invoice-service/app/domain_runtime.py /app/app/domain_runtime.py
COPY microservices/services/invoice-service/app/config.py /app/app/config.py
COPY microservices/services/invoice-service/app/routes/__init__.py /app/app/routes/__init__.py
COPY microservices/services/invoice-service/app/routes/invoices.py /app/app/routes/invoices.py
COPY microservices/services/invoice-service/app/routes/invoice_from_po.py /app/app/routes/invoice_from_po.py
COPY microservices/services/invoice-service/app/clients/__init__.py /app/app/clients/__init__.py
COPY microservices/services/invoice-service/app/clients/workflow_context.py /app/app/clients/workflow_context.py
COPY microservices/services/invoice-service/app/clients/lab_cost.py /app/app/clients/lab_cost.py
COPY microservices/services/invoice-service/app/clients/finance.py /app/app/clients/finance.py
COPY microservices/scripts/migrate_domain_database.py /app/migrate_domain_database.py
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8014
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 CMD curl -f http://localhost:8014/health || exit 1
CMD ["uvicorn", "app.domain_runtime:app", "--host", "0.0.0.0", "--port", "8014"]
