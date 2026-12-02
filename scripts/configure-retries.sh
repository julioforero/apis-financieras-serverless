#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
[[ -f "$STATE/manifest" ]] || { echo 'Sin manifiesto; no se modifica ningun recurso.' >&2; exit 1; }
mapfile -t manifest < "$STATE/manifest"
[[ "${manifest[0]:-}" == "$PROJECT_ID" && "${manifest[1]:-}" == "$REGION" ]] || exit 1
grep -Fxq trigger "$STATE/created" || { echo 'Trigger no registrado.' >&2; exit 1; }
SUB="$(gc eventarc triggers describe academico-eventos-trigger --location="$REGION" --format='value(transport.pubsub.subscription)')"
[[ "$SUB" == "projects/$PROJECT_ID/subscriptions/eventarc-"* ]] || { echo 'Suscripcion inesperada.' >&2; exit 1; }
TOPIC="$(gc pubsub subscriptions describe "$SUB" --format='value(topic)')"
[[ "$TOPIC" == "projects/$PROJECT_ID/topics/academico-eventos-financieros" ]] || exit 1
# Sin DLQ. Retencion finita: un fallo persistente puede perderse al expirar.
gc pubsub subscriptions update "$SUB" --min-retry-delay=10s --max-retry-delay=60s --message-retention-duration=1h
gc pubsub subscriptions describe "$SUB" --format='yaml(name,retryPolicy,messageRetentionDuration)'
