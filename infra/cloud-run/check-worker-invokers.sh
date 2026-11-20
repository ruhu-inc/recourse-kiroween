#!/usr/bin/env bash
# Read-only verification of Cloud Run invoker IAM bindings on recourse-worker.
# Fails non-zero if any principal outside the Tasks and Scheduler service
# accounts holds roles/run.invoker.
#
# Usage: bash infra/cloud-run/check-worker-invokers.sh [PROJECT] [REGION]
set -euo pipefail

PROJECT="${1:-recourse-513902}"
REGION="${2:-europe-west1}"
ALLOWED_TASKS="serviceAccount:recourse-tasks-invoker@${PROJECT}.iam.gserviceaccount.com"
ALLOWED_SCHED="serviceAccount:recourse-scheduler@${PROJECT}.iam.gserviceaccount.com"

MEMBERS="$(gcloud run services get-iam-policy recourse-worker \
  --project="$PROJECT" --region="$REGION" \
  --flatten='bindings[].members' \
  --filter='bindings.role:roles/run.invoker' \
  --format='value(bindings.members)')"

UNEXPECTED=0
FOUND=0
while IFS= read -r member; do
  [[ -z "$member" ]] && continue
  FOUND=$((FOUND + 1))
  if [[ "$member" != "$ALLOWED_TASKS" && "$member" != "$ALLOWED_SCHED" ]]; then
    echo "FAIL: unexpected roles/run.invoker principal on recourse-worker: $member" >&2
    UNEXPECTED=$((UNEXPECTED + 1))
  else
    echo "OK: allowed invoker $member"
  fi
done <<< "$MEMBERS"

if [[ "$FOUND" -eq 0 ]]; then
  echo "FAIL: no roles/run.invoker bindings found on recourse-worker" >&2
  exit 1
fi
if [[ "$UNEXPECTED" -gt 0 ]]; then
  exit 1
fi
echo "PASS: recourse-worker roles/run.invoker is restricted to Tasks and Scheduler service accounts."
