#!/usr/bin/env bash
# Build the backend image from the current commit, pin its digest in both
# service files, and migrate the database with that same image. Run this BEFORE
# deploy-release.sh, which applies the service files exactly as pinned here.
#
# Needs a signed-in gcloud with Cloud Build, Artifact Registry and Cloud Run
# rights on the project. Run from a clean checkout of the commit to release:
#   bash infra/cloud-run/build-release-image.sh
# Pass --no-migrate to build and pin only.
set -euo pipefail
trap 'echo "Image release stopped at line $LINENO (exit $?)." >&2' ERR

P=recourse-513902
R=europe-west1
REPO="$R-docker.pkg.dev/$P/recourse/backend"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
MIGRATE=1
[[ "${1:-}" == "--no-migrate" ]] && MIGRATE=0

cd "$ROOT"
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing to build: the working tree has uncommitted changes." >&2
  exit 1
fi
SHA="$(git rev-parse --short=12 HEAD)"

echo "== Building $REPO:$SHA with Cloud Build (upload limited by backend/.gcloudignore)"
gcloud builds submit backend --project="$P" --region="$R" --tag="$REPO:$SHA"

DIGEST="$(gcloud artifacts docker images describe "$REPO:$SHA" --project="$P" \
  --format='value(image_summary.digest)')"
[[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "Could not read the image digest." >&2; exit 1; }
IMAGE="$REPO@$DIGEST"
echo "== Built $IMAGE"

echo "== Pinning the digest in the API and worker service files"
for f in infra/cloud-run/api-service.yaml infra/cloud-run/worker-service.yaml; do
  # Only the backend image line changes; the ClamAV sidecar keeps its own pin.
  sed -i.bak -E "s#(image: )$R-docker\.pkg\.dev/$P/recourse/backend@sha256:[0-9a-f]{64}#\1$IMAGE#" "$f"
  rm -f "$f.bak"
  grep -q "$IMAGE" "$f" || { echo "Pin did not apply to $f." >&2; exit 1; }
done

if [[ "$MIGRATE" == 1 ]]; then
  echo "== Migrating the database with the same image (job recourse-migrate)"
  gcloud run jobs update recourse-migrate --project="$P" --region="$R" --image="$IMAGE"
  gcloud run jobs execute recourse-migrate --project="$P" --region="$R" --wait
fi

echo "== Done. Commit the pinned service files, then run deploy-release.sh:"
echo "   git commit -am 'Pin backend image $SHA ($DIGEST)'"
echo "   Record in the release notes: commit $SHA, image $DIGEST, migration run above."
