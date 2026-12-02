# Alternativa para imagen preconstruida de Terraform; contexto: raiz del repositorio.
FROM python:3.12-slim
WORKDIR /app
COPY services/function/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY common common
COPY services/function/main.py main.py
USER 10001
CMD ["sh", "-c", "exec functions-framework --target=process_event --signature-type=cloudevent --port=${PORT:-8080}"]
