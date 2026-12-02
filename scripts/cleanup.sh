#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
mkdir -p "$STATE"
exec 9>"$STATE/operation.lock"
flock -n 9 || { echo 'Otra operacion usa este estado.' >&2; exit 1; }
[[ -f "$STATE/manifest" ]] || { echo 'Sin manifiesto; no se borra nada.'; exit 1; }
[[ ! -e "$STATE/pending" ]] || { echo 'Creacion ambigua pendiente: revisar manualmente antes de borrar.'; exit 1; }
mapfile -t manifest < "$STATE/manifest"
[[ "${manifest[0]:-}" == "$PROJECT_ID" && "${manifest[1]:-}" == "$REGION" ]] || exit 1
cat "$STATE/created"
read -r -p "Escriba BORRAR $PROJECT_ID para confirmar: " confirmation
[[ "$confirmation" == "BORRAR $PROJECT_ID" ]] || exit 1
# Solo etiquetas registradas por creaciones exitosas; no adoptar recursos de otra ejecucion.
mapfile -t tags < "$STATE/created"
for ((i=${#tags[@]}-1; i>=0; i--)); do
  tag="${tags[i]}"
  case "$tag" in
    key) gc services api-keys delete academico-cliente --location=global ;;
    gateway) gc api-gateway gateways delete academico-gateway --location="$REGION" ;;
    config) gc api-gateway api-configs delete academico-v1 --api=academico-finanzas ;;
    gateway-api) gc api-gateway apis delete academico-finanzas ;;
    trigger) gc eventarc triggers delete academico-eventos-trigger --location="$REGION" ;;
    function) gc run services delete academico-funcion --region="$REGION" ;;
    api) gc run services delete academico-api --region="$REGION" ;;
    database)
      gc projects remove-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa funcion)" \
        --role=roles/datastore.user --condition="expression=resource.name == 'projects/$PROJECT_ID/databases/academico-eventos',title=academico_database" --format=none
      gc firestore databases delete --database=academico-eventos ;;
    evidence-sub) gc pubsub subscriptions delete academico-evidencias ;;
    topic) gc pubsub topics delete academico-eventos-financieros ;;
    bucket) gc storage rm --recursive "gs://$BUCKET" ;;
    repo) gc artifacts repositories delete academico-images --location="$REGION" ;;
    sa:build)
      gc projects remove-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa build)" --role=roles/run.builder --condition=None --format=none
      gc iam service-accounts delete "$(sa build)" ;;
    sa:api|sa:funcion|sa:gateway|sa:eventarc) gc iam service-accounts delete "$(sa "${tag#sa:}")" ;;
    *) echo "Etiqueta no reconocida: $tag" >&2; exit 1 ;;
  esac
  # Guardar progreso solo despues de borrar correctamente; un fallo detiene limpieza.
  head -n "$i" "$STATE/created" > "$STATE/created.tmp"
  mv "$STATE/created.tmp" "$STATE/created"
done
mv "$STATE/manifest" "$STATE/manifest.cleaned"
echo 'Limpieza terminada. No se eliminan APIs, proyecto, agentes Google ni historial de logs/builds.'
