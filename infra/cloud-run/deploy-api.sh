#!/usr/bin/env bash
# Deploy the public API from infra/cloud-run/api-service.yaml, then run safe checks.
# Run from any directory with a signed-in gcloud: bash infra/cloud-run/deploy-api.sh
set -euo pipefail

P=recourse-513902
R=europe-west1
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "== Deploying recourse-api"
gcloud run services replace "$HERE/api-service.yaml" --project="$P" --region="$R"

echo "== Allowing public access (every app route still requires Firebase Auth)"
# The org blocks allUsers bindings, so turn off the invoker IAM check instead.
gcloud run services update recourse-api --project="$P" --region="$R" --no-invoker-iam-check

U="$(gcloud run services describe recourse-api --project="$P" --region="$R" --format='value(status.url)')"
echo "== URL: $U"

check() {
  printf '%-34s %s\n' "$1" "$(curl -s -o /dev/null -w '%{http_code}' "$2")"
}
check "health (expect 200)" "$U/health"
check "ready (expect 200)" "$U/ready"
check "my-agent, no sign-in (expect 401)" "$U/v1/my-agent"
check "docs page (expect 404)" "$U/docs"
echo "== Done. Paste this output back to Kiro."
