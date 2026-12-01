#!/usr/bin/env bash
# Apply the worker and API service files, then publish the website to Firebase Hosting.
# Needs a signed-in gcloud and firebase CLI. Run: bash infra/cloud-run/deploy-release.sh
# The service files pin a backend image digest: run build-release-image.sh first so
# the services, the migrated schema and the website all come from the same commit.
set -euo pipefail
trap 'echo "Release stopped at line $LINENO (exit $?)." >&2' ERR

P=recourse-513902
R=europe-west1
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

cd "$ROOT"
# The services pin an image built from a clean commit (build-release-image.sh);
# the website must come from that same committed tree, never from local edits.
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing to release: the working tree has uncommitted changes." >&2
  git status --short >&2
  exit 1
fi
echo "== Releasing commit $(git rev-parse --short=12 HEAD)"

# Public pages with a blank still to fill in (<mark class="todo">) must not go live.
if TODO="$(grep -rl 'class="todo"' "$ROOT/frontend/public" 2>/dev/null)"; then
  echo "Refusing to release: these pages still have details to fill in:" >&2
  echo "$TODO" >&2
  exit 1
fi

echo "== Worker (private, ClamAV sidecar, Bedrock role)"
gcloud run services replace "$ROOT/infra/cloud-run/worker-service.yaml" --project="$P" --region="$R"

echo "== API (public, Clerk-guarded, Bedrock role)"
gcloud run services replace "$ROOT/infra/cloud-run/api-service.yaml" --project="$P" --region="$R"

echo "== Building the website with the production Clerk key"
cd "$ROOT/frontend"
# A private cache avoids a root-owned ~/.npm (EACCES) breaking the install.
NPM_CACHE="$(mktemp -d)"
npm ci --cache "$NPM_CACHE" --no-audit --no-fund
rm -rf "$NPM_CACHE"
rm -rf dist
# Type-check first: vite build alone strips types without checking them.
npx tsc -b
npx vite build --mode production
if grep -qE 'pk_test_[A-Za-z0-9]{20,}' dist/assets/*.js; then
  echo "Refusing to publish: the build contains a development Clerk key." >&2
  exit 1
fi

echo "== Linking Firebase to the project and making sure the site exists"
# Read the whole list first: with pipefail, `grep -q` closing the pipe early can
# make the listing itself fail and wrongly report the project as missing.
FIREBASE_PROJECTS="$(firebase projects:list 2>/dev/null || true)"
if ! grep -q "$P" <<<"$FIREBASE_PROJECTS"; then
  firebase projects:addfirebase "$P"
fi
# The default site already exists once Firebase is linked; create it only if the
# Hosting API reports it missing. Never prompt.
if ! firebase hosting:sites:get "$P" --project "$P" >/dev/null 2>&1; then
  firebase hosting:sites:create "$P" --project "$P" --non-interactive
fi

echo "== Publishing Firebase Hosting"
cd "$ROOT"
firebase deploy --project "$P" --only hosting

U="$(gcloud run services describe recourse-api --project="$P" --region="$R" --format='value(status.url)')"
check() { printf '%-36s %s\n' "$1" "$(curl -s -o /dev/null -w '%{http_code}' "$2")"; }
check "API ready (expect 200)" "$U/ready"
check "API my-agent, no sign-in (expect 401)" "$U/v1/my-agent"
check "Website (expect 200)" "https://$P.web.app/"
check "Website -> API ready (expect 200)" "https://$P.web.app/ready"
echo "== Done. Paste this output back to Kiro."
