FROM python:3.12-slim
WORKDIR /app
RUN useradd --system --uid 10001 --create-home verifier
COPY microservices/services/kubernetes-verifier/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/kubernetes-verifier/app ./app
ENV PYTHONUNBUFFERED=1
EXPOSE 8130
USER 10001:10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8130", "--no-server-header"]
