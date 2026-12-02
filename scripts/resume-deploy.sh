#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
[[ -d "$STATE" ]] || { echo 'No existe .state del despliegue parcial.' >&2; exit 1; }
exec 9>"$STATE/operation.lock"
flock -n 9 || { echo 'Otra operacion usa este estado.' >&2; exit 1; }
exec "${PYTHON:-python3}" "$ROOT/scripts/resume_deploy.py" "$@"
