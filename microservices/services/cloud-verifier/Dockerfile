FROM python:3.12-slim
WORKDIR /app
RUN useradd --system --uid 10001 --create-home verifier
COPY microservices/services/cloud-verifier/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/cloud-verifier/app ./app
ENV PYTHONUNBUFFERED=1
EXPOSE 8131
USER 10001:10001
CMD ["uvicorn", "main:app", "--app-dir", "/app/app", "--host", "0.0.0.0", "--port", "8131", "--no-server-header"]
