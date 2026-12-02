#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
export GATEWAY_URL="https://$(gc api-gateway gateways describe academico-gateway --location="$REGION" --format='value(defaultHostname)')"
export API_KEY="$(gc services api-keys get-key-string academico-cliente --location=global --format='value(keyString)')"
trap 'unset API_KEY' EXIT
"${PYTHON:-python3}" "$ROOT/scripts/integration.py"
