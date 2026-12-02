FROM python:3.12-slim
WORKDIR /app
COPY services/api/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY common common
COPY services/api services/api
USER 10001
CMD ["sh", "-c", "exec uvicorn services.api.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-access-log"]
