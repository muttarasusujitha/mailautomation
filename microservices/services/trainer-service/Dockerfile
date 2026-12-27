FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY microservices/shared /app/shared
COPY microservices/services/trainer-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/trainer-service/app/__init__.py ./app/__init__.py
COPY microservices/services/trainer-service/app/config.py ./app/config.py
COPY microservices/services/trainer-service/app/main.py ./app/main.py
COPY microservices/services/trainer-service/app/handoff.py ./app/handoff.py
COPY microservices/services/trainer-service/app/travel_supplier.py ./app/travel_supplier.py
COPY microservices/services/trainer-service/app/course_outline.py ./app/course_outline.py
COPY microservices/services/trainer-service/app/toc_pdf_template.py ./app/toc_pdf_template.py
COPY microservices/services/trainer-service/app/clients ./app/clients
COPY microservices/services/trainer-service/app/routes/__init__.py ./app/routes/__init__.py
COPY microservices/services/trainer-service/app/routes/finance_approvals.py ./app/routes/finance_approvals.py
COPY microservices/services/trainer-service/app/routes/profile_enhancements.py ./app/routes/profile_enhancements.py
COPY microservices/services/trainer-service/app/routes/resume_data.py ./app/routes/resume_data.py
COPY microservices/services/trainer-service/app/routes/shortlists.py ./app/routes/shortlists.py
COPY microservices/services/trainer-service/app/routes/trainer_automation.py ./app/routes/trainer_automation.py
COPY microservices/services/trainer-service/app/routes/trainer_membership.py ./app/routes/trainer_membership.py
COPY microservices/services/trainer-service/app/routes/trainer_portal.py ./app/routes/trainer_portal.py
COPY microservices/services/trainer-service/app/routes/trainers.py ./app/routes/trainers.py
COPY microservices/scripts/migrate_domain_database.py /app/migrate_domain_database.py
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8004
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD curl -f http://localhost:8004/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8004"]
