---
inclusion: manual
---

# Release checklist

Include this file in a chat (type `#release`) when preparing a release. It is manual because a release is a deliberate act, not something to trigger on save.

1. **Clean tree.** `git status --porcelain` must be empty. Both release scripts refuse otherwise.
2. **Checks.**
   - `cd backend && uv run ruff check app tests && uv run mypy app`
   - Backend tests for the changed areas against an isolated database: start a throwaway `pgvector/pgvector:pg16` container and set `TEST_DATABASE_URL`. Do not use the shared `recourse_test` on port 5433 for long runs.
   - `cd frontend && npm test && npx tsc -b`
   - `python3 scripts/check_spec_package.py --expected-version 0.9.0` and `python3 scripts/sync_implementation_plan.py --check`
3. **Build and pin.** `bash infra/cloud-run/build-release-image.sh` builds the backend image, pins its digest in both service files and runs the migration. Commit the pin.
4. **Release.** `bash infra/cloud-run/deploy-release.sh` deploys the worker and API, builds the website and publishes Firebase Hosting. It refuses while any public page has a `<mark class="todo">` blank.
5. **Verify live.** `https://app.getrecourse.tech/ready` returns 200, `/v1/my-agent` returns 401 without sign-in, and the new revisions log no errors (`gcloud logging read ... severity>=ERROR`).
6. **Never** push, make the repository public or change production secrets without the owner saying so.
