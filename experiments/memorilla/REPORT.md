# Memorilla comparison — 7 November 2026

**Keep Recourse's current memory approach.** In this small synthetic comparison, Memorilla did
not recover older history lost by the current window and often failed the required structured
answer format. Providing authorized history directly as text recovered those details. This
supports testing selective history retrieval before adopting latent compression; it does not
establish performance on real legal matters.

All **72 responses** completed without runtime errors: 12 development and 12 evaluation cases,
each run through current Recourse context, expanded text context and Memorilla. All arms used
the same frozen Qwen3-8B decoder, instructions, canonical facts and 256-token output limit.
The memory checkpoint generated 16 memory tokens. All model/code revisions are pinned in
[upstream.lock.json](upstream.lock.json). Raw outputs and original summaries are in
[results/runs/](results/runs/); [comparison.json](results/comparison.json) contains verified metrics.

## Primary results

The frozen primary pass requires an exact answer, correct confirmation status, all prescribed
evidence IDs, no matched excluded value and an uncapped ending, in the required answer-object schema.

| Arm | Development strict passes | Evaluation strict passes | Evaluation schema-compliant objects |
| --- | ---: | ---: | ---: |
| Current Recourse memory inputs | 7/12 | 7/12 | 12/12 |
| Expanded authorized history as text | 8/12 | 8/12 | 12/12 |
| Memorilla over expanded history | 1/12 | 2/12 | 3/12 |

These are **not pure factual-recall scores**. Memorilla sometimes returned a correct bare amount
or null without the required object. Both text arms sometimes used the string `"null"` instead
of JSON null. Expanded text also labeled a reported project name as confirmed and cited only the
prefix definition where the frozen scorer required both turns of an invoice-prefix connection.
The evidence-ID criterion is conservative; missing a prescribed ID is not necessarily a fabricated citation.

## Post-hoc answer-content diagnostic

After viewing outputs, a separate diagnostic extracts answer text from objects or scalars and
treats literal `"null"` as abstention. It ignores confirmation status and citations. **It was not
predeclared and does not replace or alter the primary scores.**

| Arm | Evaluation content matches | Matches on four older-history questions |
| --- | ---: | ---: |
| Current Recourse memory inputs | 8/12 | 0/4 |
| Expanded authorized history as text | 12/12 | 4/4 |
| Memorilla over expanded history | 8/12 | 0/4 |

Development produced the same diagnostic counts. The four older-history questions were identified
by the CPU input-availability check, not selected for favorable outputs: delivery method,
invoice-prefix connection, meeting date and project label. Memorilla returned null for the first
three and the partial label `Kestrel` for `Copper Kestrel`. Formatting alone therefore does not
explain its lack of improvement on those questions. Confirmed amounts and corrections remained
available independently of the history window; preserve that explicit authority boundary.

## Context and timing

| Evaluation arm | Median decoder prompt positions | Median output tokens | Median total request time |
| --- | ---: | ---: | ---: |
| Current Recourse | 748 | 19 | 0.176 s |
| Expanded text | 1,062.5 | 22 | 0.208 s |
| Memorilla | 226 | 2 | 0.101 s |

Memorilla used fewer decoder positions, but its median completion was only two tokens, usually
bare null. These timings **do not establish a quality-matched speedup**. Its total includes fresh
embedding, compression and decoding; no embedding cache was reused. Initialization took about
77 seconds for development and 64 seconds for evaluation and is excluded above. GPU memory after
initialization is a snapshot, not peak memory. Small samples, warm-up/order effects and differing
output lengths limit performance conclusions.

## Isolation and baseline checks

The production context builder processed all 24 fixtures in a temporary SQL schema. All 24
wrong-owner requests were refused. Captured dialogue obeyed its 20-turn/12,000-character limits;
confirmed facts survived outside the window and repeated superseded values were redacted.
Per split, required answer fragments were available in 2/6 answerable current-context inputs
and 6/6 expanded-context inputs. These earlier CPU measurements are input availability, not inference.

No matched excluded values appeared in prepared inputs or any of the 72 model responses.
Simulated deletion/revocation was enforced by an experiment wrapper before seeding or embedding.
This does not demonstrate a shipped forgetting API, semantic unlearning, or erasure from latent
caches/backups. Leak checks match fixture strings, not every possible paraphrase or obfuscation.
No real client records, legal conclusions, training or professional messages were involved.
Neither app integration nor legal coverage was activated.

## Cloud run and cost

The successful isolated VM used an H100 80 GB (81,559 MiB, driver 580.178.04), `a3-highgpu-1g`
Spot in `ruhu-ai-training`, `europe-west4-c`. The job ran from **17:05:28 to 17:12:33 UTC**.
Earlier A100 on-demand allocations and a bounded H100 Flex-start request failed for capacity.

The VM had a 90-minute automatic DELETE limit, an auto-deleting 200 GB boot disk and no service
account. Results were collected and verified before deletion. At **17:16:48 UTC**, GCP confirmed
no experiment VMs or disks remained. The conservative list-price estimate is **$1.74 before tax**,
including disk/IP and pending-request allowances; this is not an invoice. It is below the approved
$15 budget. See [resource/cleanup evidence](results/gcp_run.json) and
[official-SKU cost inputs](results/gcp_cost_plan.json). Preparatory API enables are recorded in the audit.
Standalone runner flags saying it created no cloud resources refer to the Python runner itself;
the surrounding GCP workflow did provision and delete the temporary VM.

No app runtime, dependency or deployment files changed. Protected Kiro evidence hashes remain
unchanged. Sources: [GCP SKU catalogue API](https://cloud.google.com/billing/v1/how-tos/catalog-api),
[DWS pricing](https://cloud.google.com/products/dws/pricing),
[GPU specifications](https://docs.cloud.google.com/compute/docs/gpus/).

## Limits and next decision

These are paired variants of 12 stress scenarios, not independent user samples. They compare
memory inputs using Qwen, not the end-to-end quality of the app's hosted models. The released
Stage 3 memory was not adapted to legal tasks or this JSON/citation protocol. No statistical
significance, production throughput, operating cost or legal answer quality is established.

Retain confirmed facts, corrections and owner/matter controls. If longer recall is needed, test
retrieval of older authorized history on a larger independently authored set. Revisit Memorilla
only after it demonstrates reliable structured output, provenance and useful recall under those
same controls. The current app remains unchanged.
