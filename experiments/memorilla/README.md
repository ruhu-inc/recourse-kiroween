# Memorilla memory experiment

An isolated comparison using fictional legal-matter histories. This directory does not change
Recourse's memory service, model routing, dependencies, deployment or Kiro evidence. No real
client records, statutes, legal conclusions or professional messages are used.

**Status:** completed on 7 November 2026: 24 synthetic cases × three arms, with **72 real model
responses** on a temporary H100 80 GB GPU. The VM and disks were deleted after collecting
results. See [the findings](REPORT.md), [verified comparison](results/comparison.json) and
[cleanup/cost evidence](results/gcp_run.json). These results do not support replacing current
memory with Memorilla.

## What is compared

| Arm | Memory input | Decoder |
| --- | --- | --- |
| `recourse` | Real `conversation_work.context` output: bounded dialogue and current confirmed facts | Frozen Qwen3-8B |
| `long_context` | All authorized, sanitized fixture dialogue and the same confirmed facts | The same Qwen3-8B |
| `memorilla` | The same expanded corpus, encoded and compressed by the released Stage 3 memory checkpoint; confirmed facts remain explicit | The same Qwen3-8B with memory embeddings |

The baseline captures the production context builder rather than reimplementing its history
window. The SQL fixture uses its actual ownership checks, 20-turn/12,000-character history
bounds, fact confirmation states and superseded-value redaction. The application currently
uses structured PostgreSQL facts plus bounded dialogue, not a deployed Mem0 service.

For the inference comparison, every arm receives the same authority instructions, question,
confirmed facts, greedy decoding and 256-token output budget. Source labels and the JSON answer
format are experimental presentation, not claims about the production prompt. This tests the
**memory inputs with a common decoder**, not the end-to-end quality of Recourse's hosted models.
The full-text arm separates the benefit of retaining older history from any benefit of compression.

Memorilla injects learned prompt embeddings. Its released checkpoint is coupled to Qwen3-8B
and Qwen3-Embedding-4B; it cannot be inserted as ordinary text into Recourse's current hosted
Gemini/Bedrock calls. This experiment does not attempt that integration.

## Fixtures and scoring

There are 12 scenarios with a development variant and an evaluation variant (24 total): old
confirmed amounts, old reported details, two-turn connections, corrected facts, unconfirmed
candidates, simulated forgetting, revoked sharing, another matter, another owner, jurisdiction
not inferred from residence, dates, and the character-window boundary.

The two splits are paired stress-test variants, not independent real-world samples. They do not
establish statistical significance or legal usefulness. Do not tune prompts on evaluation answers.
Gold answers and forbidden values stay in the evaluator; inference packets contain neither.

Ownership, matter scope, corrections and simulated deletion/revocation are enforced **before
embedding**. The deletion/revocation filter is an experiment wrapper, not a shipped forgetting
API. No latent memory or embedding cache is reused between snapshots. A production implementation
would also need verified erasure of stored embeddings, caches, backups and any trained state.

CPU coverage reports whether required answer fragments exist in each assembled input. It is
neither answer accuracy nor a Memorilla result. GPU scoring separately records exact answer,
confirmation status, required evidence IDs, excluded-value leakage and combined pass. Invalid
JSON, invented sources, unsupported answers, output-cap endings and runtime errors cannot pass.
Errors remain in denominators; no best-of selection or retry is performed.

## Repeat the local checks

From the repository root, with the existing local PostgreSQL test service on port **55433**:

```sh
python3 experiments/memorilla/corpus.py
backend/.venv/bin/python experiments/memorilla/capture_current.py
python3 experiments/memorilla/evaluate.py
python3 -m unittest discover -s experiments/memorilla -p 'test_*.py' -v
python3 experiments/memorilla/preflight.py
python3 experiments/memorilla/verify_isolation.py
# Verify saved GPU evidence and reproduce primary scores plus labeled diagnostics:
python3 experiments/memorilla/analyze_results.py
```

The capture accepts only loopback `recourse_local_test` on port 55433. It creates four tables
inside a fresh schema with an isolated search path and drops that schema in `finally`. It does
not read the app's existing rows, run model requests or dispatch work. The test database must
already exist; this script does not create cloud infrastructure. Do not substitute an app or
production database. Capture files bind the fixture digest and production context source hashes.

## Run actual inference on an existing GPU host

The upstream published example uses Linux, Python 3.11 and one **80 GB CUDA GPU**, downloading
about 25 GB of models. Allow additional disk space for the isolated Python/CUDA dependencies.
These scripts provision nothing and do not change a VM's services. Use a dedicated working
directory and an available GPU rather than a machine serving unrelated production traffic.

Copy this experiment directory, including `data/` and `results/current_context.json`, to that
host. `uv`, Git and a compatible NVIDIA driver must already be available. Inside that directory:

```sh
python3 setup_gpu.py
.venv/bin/python preflight.py --output results/gpu_preflight.json
.venv/bin/python run_gpu.py --split development
# Freeze the protocol after inspecting development output, then:
.venv/bin/python run_gpu.py --split evaluation
```

`setup_gpu.py` refuses this Mac before downloads. On Linux CUDA it clones only the pinned
upstream revision, preserves upstream licenses, installs into this directory's ignored `.venv`,
and downloads exact model revisions from [upstream.lock.json](upstream.lock.json). It hashes
downloaded files and saves the resolved dependency versions in ignored `artifacts/`. Core
dependency versions come from the pinned upstream; transitive dependencies are resolved at
setup time, so archive `artifacts/environment.txt` for an exact environment record. No training
datasets or model training are required.

The runner checks model file hashes and the installed wrapper against pinned source, disables
model download fallback and telemetry, and writes a new `results/runs/<run-id>/` each time.
Its child process group is bounded to 900 seconds, at most 24 cases × 3 arms, 8,192 decoder
positions and 256 output tokens per request. Oversized inputs fail rather than truncate silently.
The saved runs validate this route on an H100 with driver 580.178.04. Other hardware and
dependency environments still need their own compatibility checks.

Outputs include raw synthetic predictions, per-case errors/scores, input/output token counts,
decoder time, total request time, initialization time, environment, model hashes and GPU details.
Memorilla total request time includes document/question embedding and compression on every call;
decoder-only time does not. Prefix-cache and warm-up effects may affect latency despite rotated
arm order. GPU memory after initialization is a snapshot, not a measured peak. This small run
does not estimate production cost, throughput, or legal answer quality.

Missing hardware writes `results/gpu_status.json` with `model_quality_scores: null` and exit 2.
Incomplete GPU runs keep their partial outputs and report `incomplete`, not success.

The recorded GCP run used `ruhu-ai-training`, `europe-west4-c`, `a3-highgpu-1g` and Spot
provisioning, with a 90-minute deletion limit and no attached service account. It did not use
the app's deployment resources. [The cost plan](results/gcp_cost_plan.json) records official
SKU inputs and earlier unsuccessful allocation paths. `run_remote.sh` prevents concurrent
duplicate jobs and bounds setup to 40 minutes.

`analyze_results.py` checks all saved primary scores against the frozen evaluator, input/model
hashes and generation limits. Its **post-hoc** content diagnostic accepts bare answers and
normalizes literal `"null"` to abstention, ignoring status and citations. This separates output
format failures from content failures; it does not replace the original metric.

## Sources and attribution

- [Memorilla upstream](https://github.com/snap-stanford/memorilla), Apache-2.0.
- [Pinned inference implementation](https://github.com/snap-stanford/memorilla/blob/d8f18891a50bf33c18f04fe5167c22f51e58c9cd/memorilla/vllm.py).
- [Pinned evaluation guide](https://github.com/snap-stanford/memorilla/blob/d8f18891a50bf33c18f04fe5167c22f51e58c9cd/docs/evaluation.md).
- [Paper](https://arxiv.org/abs/2610.21375) and [published checkpoints](https://huggingface.co/memorilla/Memorilla-Qwen3-8B).

Upstream source is not vendored into the application. Keep its license and checkpoint model
cards with any downloaded or redistributed artifacts. Removing this directory removes the
experiment; no app migration or rollback is needed.
