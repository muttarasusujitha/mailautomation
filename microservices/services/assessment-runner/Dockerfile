FROM python:3.12-slim
WORKDIR /app
RUN useradd --system --uid 10001 --create-home runner
COPY microservices/services/assessment-runner/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY microservices/services/assessment-runner/app ./app
ENV PYTHONUNBUFFERED=1
EXPOSE 8120
USER 10001:10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8120", "--no-server-header"]
