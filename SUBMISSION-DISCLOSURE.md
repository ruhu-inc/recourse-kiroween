# Kiroween 2026 submission disclosure

**Status:** working disclosure, prepared under spec task 10.5 on 2026-11-05. Recheck and complete it under task 10.4 before submitting.
**Entrant:** Ijidai Lassa (sole commit author in this repository; see "Outside contributions").
**Proposed category:** Frankenstein, conditional on the finished build (decision D12). No bonus category has been chosen.

The Kiroween 2026 official rules ask entrants to disclose pre-existing code or work incorporated into a project, beyond standard frameworks, libraries and starter templates. They also require that third-party SDKs, APIs and data are used with authorisation, and that open-source use complies with its licences. This file records what the repository actually contains or depends on. Where the repository holds no evidence, it says "none known" or "owner to confirm" instead of guessing.

Rules source: [Kiroween 2026 Official Rules](https://kiroween.devpost.com/rules), fetched 2026-11-05.

## 1 Pre-existing work by the entrant

| Item | What it is | How this project uses it | Evidence in repo |
|---|---|---|---|
| Open Alvary (`open.alvary.ai`) | Existing legal-data product (D04: "Both products already exist") | Planned P0 retrieval source for public law through an adapter based on an inspected Open Alvary checkout (`/Users/ijidailassa/projects/open-alvary`, HEAD `8feaa0d3…`, inspected 2026-10-31; docs/10). **No Open Alvary code is copied into this repository and no adapter is implemented yet.** Authenticated deployed access is unverified (task 10.11). | docs/06 D04, D27; docs/10 §1 |
| Alvary (`alvary.ai`) | Existing professional legal workspace (D04) | Not integrated. A compatible intake handoff is P1 and off by default (`ALVARY_HANDOFF_ENABLED=false`). | backend/app/core/config.py; docs/04 |
| Foundation specification package | Docs 01–12, the initial requirements/design/tasks, steering files, `KIRO_START_HERE.md`, the reading editions and the `scripts/` preflight tools | Planning input that Kiro implements from. First committed in `f5761b8` at 2026-10-31 04:29 UTC. File creation times in this working copy run from 2026-10-30 23:23 UTC, after the Submission Period opened (2026-10-30 16:00 UTC). docs/05 §8 calls them "prepared specifications" that are inputs for Kiro. **Owner to confirm** where and with which tool these documents were drafted before import, and whether any drafting predates 2026-10-30 09:00 PT. | git log; docs/05 §8; R15.5 |
| `.opensrc/` reference library | A symlink to `/Users/ijidailassa/projects/jana-meta/.opensrc/`, holding cloned public repositories (`repos/github.com/…`) and two internal reference projects (`gbrain`, `paperclip`) | Read-only pattern references for Kiro (steering `opensrc-references.md`: "extract the pattern; do not copy verbatim"). The symlink is gitignored and not part of the submission. No systematic check for copied code has been run; **owner to confirm** nothing was copied verbatim. | .gitignore; .kiro/steering/opensrc-references.md |

## 2 Third-party services

"Integrated" means application code calls it today. "Selected" means the stack decision names it but no live call or credentialed check has been made. No credentialed smoke test has been run for any provider (task 10.11 is open).

| Service | Provider | Use | Status on 2026-11-05 |
|---|---|---|---|
| Clerk | Clerk (SaaS, free tier per stack.md) | Authentication; RS256 JWT verified server-side; `@clerk/react` in the frontend | Integrated in code; not verified against a live tenant |
| Vertex AI, Gemini 3.8 Flash | Google Cloud, europe-west1 | Primary model, called through LiteLLM | Integrated through LiteLLM; model ID and access unverified |
| Cloud Tasks | Google Cloud, europe-west1 | Durable worker wakes with OIDC (D35) | Integrated in code (`app/workers/dispatch.py`); not deployed |
| Cloud Run | Google Cloud, europe-west1 | API service and private worker service | Deployment documented in `infra/cloud-run/README.md`; not deployed |
| Cloud SQL (PostgreSQL + pgvector) | Google Cloud, europe-west1 | Database | Selected; local development uses Docker image `pgvector/pgvector:pg16` |
| Cloud Storage, Firebase Hosting | Google Cloud | Private document storage; frontend hosting | Selected; not integrated |
| Bedrock, Claude Haiku 5.5 / Sonnet 5.5 | AWS, eu-north-1 (D37) | Planned bulk extraction and fallback models, through LiteLLM | Planned; not in use. Model strings are configured, and the account has a hold on these models (2026-12-01) |
| SES | AWS, eu-north-1 (D37) | Email notifications | Planned; not in use |
| GitHub Actions | GitHub | CI (`actions/checkout`, `actions/setup-node`, `astral-sh/setup-uv`) | Integrated (`.github/workflows/ci.yml`) |
| Kiro | AWS (hackathon sponsor) | Development tool; see KIRO_USAGE.md | In use |

Cloud credits: none are used (owner, 2026-12-01). Google Cloud, including Gemini on Vertex AI, is billed normally, and AWS is not used yet. Earlier versions of `stack.md` and decision D19 said GCP and AWS credits would pay for hosting and inference; that was wrong and has been corrected. The rules exclude projects developed with financial or preferential support from the Sponsor (AWS) or Devpost; with no AWS credits and no AWS services in use, this does not apply.

Voice components (Faster-Whisper, Pipecat) are P1 and not used.

## 3 Open-source libraries

Direct dependencies, from `backend/pyproject.toml` and `frontend/package.json`. Transitive dependencies are pinned in `backend/uv.lock` and `frontend/package-lock.json`. Licence compatibility of the full dependency tree has not been audited yet (task 10.4).

**Backend runtime:** FastAPI, Uvicorn, Gunicorn, Pydantic, pydantic-settings, psycopg 3, SQLAlchemy (asyncio), Alembic, pgvector (Python), LangGraph, langgraph-checkpoint-postgres, LiteLLM, PyJWT (crypto), cryptography, HTTPX, google-cloud-tasks, google-auth. LangGraph and the Postgres checkpointer are declared but not yet imported by application code.

**Backend development:** pytest, pytest-asyncio, Hypothesis, Ruff, mypy, testcontainers (postgres). Packaging uses uv.

**Frontend:** React, React DOM, `@clerk/react`; development with Vite, `@vitejs/plugin-react`, TypeScript and React type packages.

**Design references, not code:** the frontend's presence and timeline pattern follows x.ai's article "Designing Grok Bot for a world of persistent agents" (named as the "Grok Bot pattern" in comments in `frontend/src/components/AgentPresence.tsx` and `MatterTimeline.tsx`; the article is cited in KIRO_USAGE.md). Industry sources behind the spec are listed in docs/06 and docs/12.

## 4 Outside contributions

- **People:** none known. `git log` on 2026-11-05 shows 37 commits, all authored by Ijidai Lassa <ijidai@cued.app>, with no `Co-authored-by` or `Signed-off-by` trailers. The repository has no git remote configured yet.
- **Contracted help:** none known.
- **AI assistance:** Kiro and its agents wrote much of the code and documents under the entrant's direction, as logged in KIRO_USAGE.md. docs/06 cites earlier research "reviewed in this conversation"; the repository does not say which assistant hosted that conversation. **Owner to confirm.**
- **Professionals and sample data:** no real professional has been verified or published yet. R15.2 requires consenting, verified professionals for the recording; record their consent here (including consent to appear in a public video) when it exists.

## 5 Submission checklist status (2026-11-05)

| Rule | Status |
|---|---|
| Public GitHub repository | Not yet: no remote configured (task 10.4) |
| OSI licence detectable in the GitHub About section | `LICENSE` (MIT) at root; detection to be checked after publishing |
| `/.kiro` at root, neither it nor sub-folders in `.gitignore` | `.kiro/` committed; the `.kiro/settings/` ignore entry was removed in task 10.5 |
| Source, assets and run instructions in the repo | Incomplete: README "How to run" is a placeholder (task 10.4) |
| Functional app URL, free access for judges until 2027-01-29 13:00 PT, credentials in the form | Not deployed (tasks 10.4, 10.11) |
| Public YouTube video under 3 minutes, no unlicensed third-party marks or music | Not recorded; gated on M4 → M6 → M7 (task 10.6) |
| Kiro usage write-up | In progress (KIRO_USAGE.md) |
| English materials | Yes |
| Category named | Frankenstein proposed; confirm at submission |
| Deadline | 2026-12-04 14:00 PT (22:00 UTC, 23:00 in Nigeria); no extensions |
