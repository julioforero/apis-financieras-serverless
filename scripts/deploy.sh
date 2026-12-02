#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
command -v gcloud >/dev/null
command -v python3 >/dev/null
command -v flock >/dev/null
umask 077
mkdir -p "$STATE"
exec 9>"$STATE/operation.lock"
flock -n 9 || { echo 'Otra operacion usa este estado.' >&2; exit 1; }
# Un manifiesto antiguo vacio NO bloquea; uno con recursos nunca se sobrescribe.
if [[ -s "$STATE/created" || -e "$STATE/pending" ]]; then
  echo 'Hay recursos registrados o una creacion pendiente: revisar/limpiar antes de repetir.' >&2; exit 1
fi
# LIST debe tener exito. Un 403 o error de red aborta; nunca se interpreta como ausencia.
absent() {
  local target="$1" data
  shift
  data="$(gc "$@" --format=json)" || return 1
  python3 -c '
import json, sys
rows=json.load(sys.stdin)
assert isinstance(rows, list), "Listado no reconocido"
for row in rows:
    name=row.get("email") or row.get("name") or row.get("metadata", {}).get("name")
    if not isinstance(name, str):
        raise SystemExit("No se pudo comprobar el nombre del recurso")
    if name.rstrip("/").split("/")[-1] in sys.argv[1].split(","):
        raise SystemExit("Colision con recurso existente: " + name)
' "$target" <<< "$data"
}
# Ninguna escritura en GCP ni manifiesto antes de terminar estos controles.
gc projects describe "$PROJECT_ID" --format='value(projectId)'
for kind in api funcion gateway eventarc build; do
  absent "$(sa "$kind")" iam service-accounts list
done
absent academico-api,academico-funcion run services list --region="$REGION"
absent academico-eventos-financieros pubsub topics list
absent academico-evidencias pubsub subscriptions list
absent academico-eventos firestore databases list
absent academico-images artifacts repositories list --location="$REGION"
absent "$BUCKET" storage buckets list
absent academico-eventos-trigger eventarc triggers list --location="$REGION"
absent academico-finanzas api-gateway apis list
absent academico-gateway api-gateway gateways list --location="$REGION"
absent academico-cliente services api-keys list
# APIs ya habilitadas: no ejecutar services enable salvo el managed service NUEVO.
# Manifiesto solo despues del preflight. No se adopta ningun recurso previo.
if [[ -f "$STATE/manifest" ]]; then mv "$STATE/manifest" "$STATE/manifest.previous"; fi
printf '%s\n%s\n' "$PROJECT_ID" "$REGION" > "$STATE/manifest"
: > "$STATE/created"
create() {
  local tag="$1"
  shift
  echo "$tag" > "$STATE/pending"
  "$@"
  echo "$tag" >> "$STATE/created"
  rm "$STATE/pending"
}
NUMBER="$(gc projects describe "$PROJECT_ID" --format='value(projectNumber)')"
for service in pubsub eventarc apigateway; do
  gc beta services identity create --service="$service.googleapis.com" --format=none
done
for kind in api funcion gateway eventarc build; do
  create "sa:$kind" gc iam service-accounts create "academico-$kind" --display-name="academico $kind"
done
create repo gc artifacts repositories create academico-images --repository-format=docker --location="$REGION"
create bucket gc storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access
# Rol predefinido requerido para builds desde source; solo la identidad de build.
gc projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa build)" --role=roles/run.builder --condition=None --format=none
create topic gc pubsub topics create academico-eventos-financieros
create evidence-sub gc pubsub subscriptions create academico-evidencias --topic=academico-eventos-financieros --message-retention-duration=1d
gc pubsub topics add-iam-policy-binding academico-eventos-financieros --member="serviceAccount:$(sa api)" --role=roles/pubsub.publisher --format=none
create database gc firestore databases create --database=academico-eventos --location="$REGION" --type=firestore-native
# Rol predefinido, restringido a ESTA base. No se crean roles personalizados.
gc projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa funcion)" \
  --role=roles/datastore.user \
  --condition="expression=resource.name == 'projects/$PROJECT_ID/databases/academico-eventos',title=academico_database" --format=none
gc iam service-accounts add-iam-policy-binding "$(sa eventarc)" \
  --member="serviceAccount:service-$NUMBER@gcp-sa-pubsub.iam.gserviceaccount.com" --role=roles/iam.serviceAccountTokenCreator --format=none
cat > "$STATE/cloudbuild.yaml" <<YAML
steps:
  - name: gcr.io/cloud-builders/docker
    args: ['build', '-f', 'services/api/Dockerfile', '-t', '$IMAGE_ROOT/academico-api', '.']
images: ['$IMAGE_ROOT/academico-api']
options:
  logging: CLOUD_LOGGING_ONLY
YAML
gc builds submit "$ROOT" --config="$STATE/cloudbuild.yaml" \
  --service-account="projects/$PROJECT_ID/serviceAccounts/$(sa build)" --gcs-source-staging-dir="gs://$BUCKET/source"
create api gc run deploy academico-api --image="$IMAGE_ROOT/academico-api" --region="$REGION" \
  --service-account="$(sa api)" --no-allow-unauthenticated --invoker-iam-check --ingress=all \
  --min-instances=0 --max-instances=2 --concurrency=20 --memory=256Mi --timeout=30 \
  --set-env-vars="PROJECT_ID=$PROJECT_ID,TOPIC_ID=academico-eventos-financieros"
# Fuente minima y bucket propio: main.py + common/ en la raiz del zip.
python3 - "$ROOT" "$STATE/function.zip" <<'PY'
import sys, zipfile
from pathlib import Path
root = Path(sys.argv[1])
with zipfile.ZipFile(sys.argv[2], 'w', zipfile.ZIP_DEFLATED) as z:
    for name in ('main.py', 'requirements.txt'):
        z.write(root / 'services/function' / name, name)
    for path in (root / 'common').glob('*.py'):
        z.write(path, 'common/' + path.name)
PY
gc storage cp "$STATE/function.zip" "gs://$BUCKET/source/function.zip"
create function gc run deploy academico-funcion --source="gs://$BUCKET/source/function.zip" \
  --function=process_event --base-image=python312 --image="$IMAGE_ROOT/academico-funcion" \
  --build-service-account="projects/$PROJECT_ID/serviceAccounts/$(sa build)" \
  --region="$REGION" --service-account="$(sa funcion)" --no-allow-unauthenticated --invoker-iam-check \
  --ingress=all --min-instances=0 --max-instances=2 --concurrency=20 --memory=256Mi --timeout=30 \
  --set-env-vars="PROJECT_ID=$PROJECT_ID,DATABASE_ID=academico-eventos"
gc run services add-iam-policy-binding academico-api --region="$REGION" --member="serviceAccount:$(sa gateway)" --role=roles/run.invoker --format=none
gc run services add-iam-policy-binding academico-funcion --region="$REGION" --member="serviceAccount:$(sa eventarc)" --role=roles/run.invoker --format=none
create trigger gc eventarc triggers create academico-eventos-trigger --location="$REGION" \
  --destination-run-service=academico-funcion --destination-run-region="$REGION" \
  --event-filters=type=google.cloud.pubsub.topic.v1.messagePublished \
  --transport-topic="projects/$PROJECT_ID/topics/academico-eventos-financieros" --service-account="$(sa eventarc)"
bash "$ROOT/scripts/configure-retries.sh"
export BACKEND_URL="$(gc run services describe academico-api --region="$REGION" --format='value(status.url)')"
python3 - "$ROOT/gateway/openapi.yaml" "$STATE/openapi.yaml" <<'PY'
import os, sys
from pathlib import Path
Path(sys.argv[2]).write_text(Path(sys.argv[1]).read_text().replace('${BACKEND_URL}', os.environ['BACKEND_URL']))
PY
create gateway-api gc api-gateway apis create academico-finanzas
create config gc api-gateway api-configs create academico-v1 --api=academico-finanzas --openapi-spec="$STATE/openapi.yaml" --backend-auth-service-account="$(sa gateway)"
create gateway gc api-gateway gateways create academico-gateway --api=academico-finanzas --api-config=academico-v1 --location="$REGION"
MANAGED_SERVICE="$(gc api-gateway apis describe academico-finanzas --format='value(managedService)')"
gc services enable "$MANAGED_SERVICE"
create key gc services api-keys create --key-id=academico-cliente --display-name=academico-cliente --api-target="service=$MANAGED_SERVICE" --format=none
echo 'Despliegue terminado. Prueba: bash scripts/test-e2e.sh'
