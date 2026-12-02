#!/usr/bin/env bash
set -euo pipefail
export PROJECT_ID="${PROJECT_ID:-transglobal-gcp-pr}"
export REGION="${REGION:-us-central1}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE="$ROOT/.state"
BUCKET="${PROJECT_ID}-academico-build"
IMAGE_ROOT="$REGION-docker.pkg.dev/$PROJECT_ID/academico-images"
sa() { echo "academico-$1@$PROJECT_ID.iam.gserviceaccount.com"; }
gc() { gcloud --project="$PROJECT_ID" --quiet "$@"; }
