# Kiroween 2026 submission disclosure

**Status:** working disclosure, initially prepared under spec task 10.5 on 2026-11-05 and reconciled against `main` on 2026-12-01. Recheck and complete it under task 10.4 before submitting.
**Entrant:** Ruhu, Inc., which owns Recourse and Open Alvary. Representative: Ijidai Lassa, founder and sole author in this repository (see "Outside contributions").
**Proposed category:** Frankenstein, conditional on the finished build (decision D12). No bonus category has been chosen.

The Kiroween 2026 official rules ask entrants to disclose pre-existing code or work incorporated into a project, beyond standard frameworks, libraries and starter templates. They also require that third-party SDKs, APIs and data are used with authorisation, and that open-source use complies with its licences. This file records what the repository actually contains or depends on. Where the repository holds no evidence, it says "none known" or "owner to confirm" instead of guessing.

Rules source: [Kiroween 2026 Official Rules](https://kiroween.devpost.com/rules), fetched 2026-11-05.

## 1 Pre-existing work by the entrant

| Item | What it is | How this project uses it | Evidence in repo |
|---|---|---|---|
| Open Alvary (`open.alvary.ai`) | Existing legal-data product (D04: "Both products already exist") | P0 retrieval source for public law through a newly written HTTP adapter (`backend/app/legal/open_alvary/`). **No Open Alvary code is copied into this repository.** Authenticated contract check (`backend/evidence/gate-4.1-open-alvary-2026-11-20.json`) and read-only live adapter check (`backend/evidence/gate-4.2-open-alvary-adapter-2026-11-25.json`: 269 catalogued sources, 187 open full-text sources, 473 published versions across `ng` and `rw`; retrieval, anchors, version text, currentness and `/changes` verified; dated queries currently return no text and current-law queries retry undated with limits disclosed) passed. Live legal-quality evaluation and category activation gates remain open. | `backend/app/legal/open_alvary/`; `backend/evidence/gate-4.1-open-alvary-2026-11-20.json`; `backend/evidence/gate-4.2-open-alvary-adapter-2026-11-25.json`; docs/06 D04, D27; docs/10 §1 |
| Foundation specification package | Docs 01–15, the seventeen Kiro specs (thirteen P0 feature specs, the roadmap, and unscheduled `legal-agents`, `billing`, and `mobile-app` specs), steering files, `KIRO_START_HERE.md`, the Markdown reading edition and the `scripts/` preflight tools | Planning input that Kiro implements from. First committed in `f5761b8` at 2026-10-31 04:29 UTC. File creation times in this working copy run from 2026-10-30 23:23 UTC, after the Submission Period opened (2026-10-30 16:00 UTC). docs/05 §8 calls them "prepared specifications" that are inputs for Kiro. **Owner to confirm** where and with which tool these documents were drafted before import, and whether any drafting predates 2026-10-30 09:00 PT. | git log; docs/05 §8; R15.5 |
| `.opensrc/` reference library | A symlink to `/Users/ijidailassa/projects/jana-meta/.opensrc/`, holding cloned open-source repositories (`repos/github.com/…`, plus `gbrain` and `paperclip`) | Read-only pattern references for Kiro (steering `opensrc-references.md`: "extract the pattern; do not copy verbatim"). The symlink is gitignored and not part of the submission. **Owner confirmed, 2026-12-04:** every project in the library is open source; patterns were learned from them and no code was copied into this repository. No automated check for copied code has been run. | `.gitignore`; `.kiro/steering/opensrc-references.md` |

## 2 Third-party services

"Deployed" means staging cloud resources exist and have dated checks in `backend/evidence/gate-*.json`. "Integrated" means application code calls it today. "Planned" means the stack decision names it but it is not in use. Staging deployment and partial live readiness checks ran on 2026-11-10/11/20 and 2026-11-25; full signed-in Clerk browser flow, end-to-end Cloud Tasks wake/restart recovery, Bedrock access, and pilot/release gates remain open.

| Service | Provider | Use | Status on 2026-12-01 |
|---|---|---|---|
| Clerk | Clerk (SaaS, free tier per stack.md) | Authentication; RS256 JWT verified server-side; `@clerk/react` in the frontend | Integrated and configured on staging (`clerk.getrecourse.tech`); JWKS verified (`200`) and unauthenticated `/v1/my-agent` refused (`401`); full signed-in browser session check still open |
| Vertex AI, Gemini 3.8 Flash | Google Cloud, `global` endpoint (D39) | Primary, bulk and fallback model roles in staging (`api-service.yaml`, `worker-service.yaml`), called through LiteLLM | Integrated and live-verified via bounded synthetic ping (`backend/evidence/gate-5.1-vertex-primary-2026-11-20.json`, HTTP 200 on `global`) |
| Cloud Tasks | Google Cloud, `europe-west1` | Durable worker wakes with OIDC (D35) | Integrated (`app/workers/dispatch.py`); queue `recourse-jobs` deployed and `RUNNING` (`gate-5.1-worker-reconcile-and-storage-2026-11-20.json`); end-to-end client task wake and restart recovery still open |
| Cloud Run & Cloud Scheduler | Google Cloud, `europe-west1` | Public API service (`recourse-api`), private worker service (`recourse-worker`) with ClamAV 1.4 sidecar pinned by digest, migration job (`recourse-migrate`), and reconcile scheduler (`recourse-reconcile`) | Deployed in staging; live readiness probes, private worker refusal (`404`), ClamAV sidecar start, and OIDC `POST /tasks/reconcile` (`200`) verified (`gate-5.1-cloud-run-deploy-2026-11-20.json`, `gate-5.1-worker-reconcile-and-storage-2026-11-20.json`) |
| Cloud SQL (PostgreSQL 16 + pgvector) | Google Cloud, `europe-west1` | Database (`recourse-pg`), accessed via Cloud SQL Python Connector with IAM auth (`cloud_sql_iam`) | Deployed in staging with migrations applied via `recourse-migrate`; local development uses Docker image `pgvector/pgvector:pg16` |
| Cloud Storage & Firebase Hosting | Google Cloud (`europe-west1`) | Private document storage (`gs://recourse-private-documents-recourse-513902`) and frontend hosting (`recourse-513902`) | Deployed in staging; bucket posture (uniform access, public access prevention enforced, versioning, 7-day soft delete) and Hosting delivery verified (`gate-5.1-cloud-run-deploy-2026-11-20.json`, `gate-5.1-worker-reconcile-and-storage-2026-11-20.json`); custom domain `getrecourse.tech` records still to be completed |
| Bedrock, Claude Haiku 5.5 / Sonnet 5.5 | AWS, `eu-north-1` (D37) | Planned bulk extraction and fallback models, through LiteLLM | Planned; **not in use**. Model strings are configured in defaults/rates, but account `008582146518` has a `0.0` quota / `PermissionDeniedError` hold (`gate-5.1-bedrock-eu-north-1-2026-11-20.json`); staging routes bulk and fallback to Vertex AI Gemini |
| SES | AWS, `eu-north-1` (D37) | Email notifications | Planned; **not in use** (sandbox only; no mail sent) |
| GitHub Actions | GitHub | CI (`actions/checkout`, `actions/setup-node`, `astral-sh/setup-uv`) | Integrated (`.github/workflows/ci.yml`) |
| Kiro | AWS (hackathon sponsor) | Development tool; see `KIRO_USAGE.md` | In use |

Cloud credits: none are used (owner, 2026-12-01, commit `f1e48b1`). Google Cloud, including Gemini on Vertex AI, is billed normally, and AWS is not used yet. Earlier versions of `stack.md` and decision D19 said GCP and AWS credits would pay for hosting and inference; that was wrong and has been corrected. The rules exclude projects developed with financial or preferential support from the Sponsor (AWS) or Devpost; with no AWS credits and no AWS services in use, this does not apply.

Voice components (Faster-Whisper, Pipecat) are P1 and not used. Billing core and a provider adapter seam exist in code, but no live payment processor is integrated or enabled. M8–M10 legal-agent records, APIs, work plans and UI are scaffolded in code without an autonomous legal-agent worker runner yet.

## 3 Open-source libraries

Direct dependencies, from `backend/pyproject.toml` and `frontend/package.json`. Transitive dependencies are pinned in `backend/uv.lock` and `frontend/package-lock.json`. Licence compatibility of the full dependency tree has not been audited yet (task 10.4).

**Backend runtime:** FastAPI, Uvicorn, Gunicorn, Pydantic, pydantic-settings, psycopg 3, SQLAlchemy (asyncio), Alembic, pgvector (Python), `cloud-sql-python-connector[asyncpg]`, LangGraph (`StateGraph` used by the personal agent conversation graph in `backend/app/agents/conversation.py`), LangSmith (used to disable ambient tracing for private conversations), `langgraph-checkpoint-postgres` (declared; durable worker steps currently use the application's own PostgreSQL step ledger), LiteLLM, PyJWT (crypto), cryptography, HTTPX, `google-cloud-tasks`, `google-auth`, `google-genai`, `pypdf`, `dnspython`. The private worker deployment also runs the official `clamav/clamav` container image (pinned by digest) as a local malware-scanning sidecar.

**Backend development:** pytest, pytest-asyncio, Hypothesis, Ruff, mypy, testcontainers (postgres), `types-protobuf`, `asgi-lifespan`. Packaging uses uv.

**Frontend:** React, React DOM, `@clerk/react`, `@fontsource-variable/inter`, `@fontsource-variable/jetbrains-mono`, `@fontsource-variable/source-serif-4`, `lucide-react`, `react-markdown`, `remark-gfm`; development and testing with Vite, `@vitejs/plugin-react`, TypeScript, React type packages, `react-test-renderer`, `@playwright/test`, and `@axe-core/playwright`.

**Design references, not code:** the frontend's presence and timeline pattern follows x.ai's article "Designing Grok Bot for a world of persistent agents" (named as the "Grok Bot pattern" in comments in `frontend/src/components/AgentPresence.tsx` and `MatterTimeline.tsx`; the article is cited in `KIRO_USAGE.md`). Industry sources behind the spec are listed in docs/06 and docs/12.

## 4 Outside contributions

- **People:** none known. `git log` on 2026-12-04 shows 286 commits (285 authored by `Ijidai Lassa` and 1 by `Jidayi`, the same person), with no human `Co-authored-by` or `Signed-off-by` trailers. Seven commits carry an AI `Co-authored-by` trailer from Claude Code sessions (`404e43f`, `d4ea196`, `af65e81`, `c1cd8a1`, `e9166aa`, `3bdfa4b`, `0ebaa9e`); see "AI assistance" below. Remote `origin` is `https://github.com/ruhu-inc/recourse.git`.
- **Contracted help:** none known.
- **AI assistance:** Kiro (IDE and Crew) authored the spec restructure, steering, and substantial code under the entrant's direction, as logged in `KIRO_USAGE.md`. Later owner-directed sessions (including D51/D52 unscheduled specs and late-November/Dec-1 integration work) also used Claude Code / coding-agent sessions, recorded honestly in `KIRO_USAGE.md` without misattribution to Kiro. docs/06 cites earlier research "reviewed in this conversation"; the repository does not say which assistant hosted that conversation. **Owner to confirm.**
- **Professionals and sample data:** no real professional has been verified or published yet. R15.2 requires consenting, verified professionals for the recording; record their consent here (including consent to appear in a public video) when it exists.

## 5 Submission checklist status (2026-12-01)

| Rule | Status |
|---|---|
| Public GitHub repository | Remote `https://github.com/ruhu-inc/recourse.git` configured; confirm public visibility before submission (task 10.4) |
| OSI licence detectable in the GitHub About section | `LICENSE` (MIT) at root; verify detection on GitHub |
| `/.kiro` at root, neither it nor sub-folders in `.gitignore` | `.kiro/` committed; the `.kiro/settings/` ignore entry was removed in task 10.5 |
| Source, assets and run instructions in the repo | Run instructions in `README.md`, `backend/README.md`, and `infra/cloud-run/README.md`; verify clean reproduction before submission (task 10.4) |
| Functional app URL, free access for judges until 2027-01-29 13:00 PT, credentials in the form | Staging deployed on Cloud Run + Firebase Hosting (`recourse-513902.web.app`, moving to `getrecourse.tech`); custom domain DNS, live Clerk sign-in check, judge credentials, and remaining release/pilot gates still pending (tasks 10.4, 10.11) |
| Public YouTube video under 3 minutes, no unlicensed third-party marks or music | Not recorded; gated on M4 → M6 → M7 (task 10.6) |
| Kiro usage write-up | Running log maintained in `KIRO_USAGE.md` (updated 2026-12-01); final Summary section to be written before submission |
| English materials | Yes |
| Category named | Frankenstein proposed; confirm at submission |
| Deadline | 2026-12-04 14:00 PT (22:00 UTC, 23:00 in Nigeria); no extensions |
