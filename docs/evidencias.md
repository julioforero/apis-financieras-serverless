# Evidencias mínimas

Después del despliegue autorizado, desde la raíz:

```bash
source scripts/env.sh
bash scripts/test-e2e.sh
```

Capturar dos HTTP 202 con el mismo `event_id` y resultado PASS con `documents: 1`, `CREATED`, `DUPLICATE`. No capturar claves ni tokens.

```bash
# Publicaciones del tópico en una suscripción independiente de Eventarc:
gc pubsub subscriptions pull academico-evidencias --limit=10 --auto-ack --format=json
# Logs de la función:
gc logging read 'resource.labels.service_name="academico-funcion"' --freshness=30m --limit=20 --format='table(timestamp,jsonPayload.event_id,jsonPayload.status,jsonPayload.mensaje)'
# Trigger y transporte real:
gc eventarc triggers describe academico-eventos-trigger --location="$REGION" --format=yaml
SUB="$(gc eventarc triggers describe academico-eventos-trigger --location="$REGION" --format='value(transport.pubsub.subscription)')"
gc pubsub subscriptions describe "$SUB" --format='yaml(name,retryPolicy,messageRetentionDuration)'
# Backend privado: una invocación anónima debe rechazarse.
URL="$(gc run services describe academico-api --region="$REGION" --format='value(status.url)')"
curl -sS -o /dev/null -w 'Run anonimo: HTTP %{http_code}\n' "$URL/health"
```

En consola Firestore seleccionar base `academico-eventos`, colección `eventos`, documento del UUID mostrado por la prueba. Capturar datos de laboratorio y `processed_at`; el ID aparece una sola vez. Capturar también el Gateway y el trigger apuntando a la función.

Pruebas locales: `pytest -q`. No presentar despliegue, integración ni políticas reales como verificados hasta ejecutar los comandos. No hay DLQ en esta versión mínima.
