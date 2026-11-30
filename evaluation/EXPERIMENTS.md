# RAG experiments and interview evidence

The remaining evaluation tooling is implemented. Runs on 2026-11-30 are
**development diagnostics**, not independent test-set or human-validated scores.
The original Gemini runs had incomplete judgments because of quota and evidence
validation failures. OpenRouter continuation results are recorded separately below.
Failed calls and rejected judge outputs remain in the evidence.

Open [the offline dashboard](dashboard/index.html) in a browser. It contains
the recorded runs, experiment filters, per-question inspection, raw provenance,
latency and usage summaries, and report downloads. It needs no API key or server.

The dashboard has since been redesigned with embedded Geist fonts, light/dark
themes, experiment navigation, metric switching, searchable questions, readable
retrieved passages and claim judgments, plus expandable raw records. The design
uses the [dashboard-design skill](https://github.com/abdiraimov-otabek/dashboard-design-skill)
and the local existing-project redesign skill. Evidence limitations remain visible
rather than hidden in tooltips. Font licenses are in `assets/`.

## Completed three-model rewrite comparison

All three requested models now have twelve successful rewritten queries on the
same fixed conversations, prompt, corpus, and 192-token cap, with reasoning
disabled. Scores were recomputed from the saved retrieval rows, and each query
was checked against a successful recorded API response.

| Model | Reference-section Hit@5 | MRR@5 | Failed API attempts retained |
| --- | --- | --- | --- |
| Nemotron Ultra | 10/12 | 0.667 | 0 |
| Nemotron Super VL | 10/12 | 0.667 | 0 |
| ERNIE Flash | 11/12 | 0.792 | 2 |

The raw-question baseline hit 5/12; history concatenation hit 12/12 with no LLM
rewrite request. ERNIE's completed result is 11/12, compared with 10/12 for each
NVIDIA model. This small constructed set does not establish general superiority.
ERNIE required cooldown/resumption after two HTTP 429 responses; its final score
contains twelve successful rewrites and zero fallback queries. API latency
summaries in `model-comparison.json` explicitly include successful calls only;
failed attempts and request pacing must not be hidden in a production SLO claim.

`completion-status.json` identifies all five current completed results. The
dashboard labels earlier attempts **Historical** and defaults to current runs.
The older partial files are preserved as evidence of the actual work, not pending
current experiments. Human review and the separate held-out evaluation remain
future validation work; neither is represented as completed here.

## Completed audit: current results

Use `results/2026-11-30-completed-v3-ultra-graded` and
`results/2026-11-30-completed-final-ultra-faithfulness` for the completed audit.
Earlier partial runs remain historical artifacts and are not silently overwritten.

| Evaluation | Completed scope | Result |
| --- | --- | --- |
| Pooled relevance | 8/8 fixed query pools | Dense pooled Recall@5 0.821, NDCG@5 0.856; BM25 0.659 and 0.680; MRR@5 1.000 for both |
| Answer audit | 12/12 cases | Nine LLM judgments plus three deterministic empty-context refusal controls |
| Claim support | Eight substantive answers, 70 extracted claims | 66/70 (94.3%) judged supported; three answers contain unsupported claims |
| Refusals | Four total | One identified by the LLM; three exact application fallback responses verified against empty context |

The raw judge outputs contain 73 claims. Three are attached to the LLM-labeled
refusal response and are excluded from the primary score, leaving 70 claims in
eight substantive answers. `faithfulness_report.py` performs this offline metric
recomputation without changing any labels or making API calls. Both the original
all-response aggregate (69/73) and the corrected primary denominator (66/70)
remain auditable; use the latter for substantive-answer faithfulness.

The final relevance case repeatedly combined parts of different long evidence
IDs. A fresh, logged judgment used short aliases grouped by document, preserving
the same exact excerpts, grading criteria, and source-membership checks. Its
successful result is not a manual label correction. Seven valid earlier query
judgments were retained with explicit source-run lineage.

The three literal empty-context refusals do not need an LLM to establish their
control-flow behavior. The deterministic rule accepts only the exact recorded
production refusal, `retrieval_refusal` status, empty passages, and empty sources.
It assigns no factual claims and no perfect-support score. Other answers cannot
pass this rule. Raw unsuccessful judge attempts remain in the inherited call log.
The report separates LLM-judged cases from deterministic controls.

**Interpretation:** 94.3% is automated, same-model claim support within this small
cohort. It is not answer accuracy, human agreement, a hallucination-reduction
percentage, or evidence that the answer generator improved. Claims within an
answer are correlated; 70 claims are not 70 independent test questions. The
relevance and answer cases overlap the development question set. Only human
review and an independent frozen test set can support stronger generalization.

A precise interview statement is: “I completed an eight-query pooled retrieval
audit and a twelve-case answer audit, preserving raw outputs and rejecting invalid
source references. The automated judge supported 66 of 70 claims across eight
substantive answers; I kept refusals separate and disclosed same-model bias.”

The completed relevance scores were recomputed from saved qrels, and every
selected excerpt and refusal control was revalidated against its source artifact.
These checks establish arithmetic and source integrity, not semantic human agreement.
The completion and repair runners have 74 passing regression tests together with
the existing application suite. To reproduce the last format-repair/control step:

```powershell
.venv/Scripts/python.exe -m evaluation.finalize_audit --source-prefix evaluation/results/2026-11-30-completion-v2 --output-prefix evaluation/results/2026-11-30-completed-v3 --max-calls 1
```

Existing successful checkpoints are reused. A new full measurement needs a new
prefix; copied source records are explicitly inherited, not fresh API calls.

## OpenRouter continuation: November 30

The [OpenRouter SDK setup](https://openrouter.ai/docs/guides/community/openai-sdk)
uses `https://openrouter.ai/api/v1`; the supplied key authenticated successfully.
All three requested IDs appeared in the catalog. Minimal completion probes
succeeded for `nvidia/nemotron-3-ultra-550b-a55b:free` and
`nvidia/nemotron-3.5-super-vl:free`. `baidu/ernie-5.5-flash-preview:free`
returned HTTP 429. This checks availability, not comparative answer quality.
The catalog and all probe records are in `results/2026-11-30-openrouter-provider-check`.

The account reported a 50-request daily free allowance and 46 remaining before
the experiments. We prioritized a fixed-set Ultra evaluation rather than claim a
complete three-model comparison. No paid route was substituted. Evaluation calls
requested temperature 0 and reasoning disabled; probe calls used provider defaults
for reasoning. Caps remained 192 tokens for rewriting, 1024 for answers, and 4096
for judges. The [reasoning setting](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)
and each request's usage are preserved in `calls.jsonl`.

### Completed conversational retrieval comparison

| Strategy | Reference-section Hit@5 | MRR@5 | API rewrite failures |
| --- | --- | --- | --- |
| Raw follow-up | 5/12 (41.7%) | 0.417 | Not applicable |
| History concatenation | 12/12 (100%) | 0.808 | No API required |
| Nemotron Ultra rewrite | 10/12 (83.3%) | 0.667 | 0/12 |

Source: `results/2026-11-30-openrouter-ultra-rewriting`. These are the same twelve
predeclared, constructed conversations and fixed corpus used by the earlier run.
Ultra doubled hits versus context-free follow-ups, but history concatenation did
better and required no rewrite call. This supports an engineering comparison,
not a general claim of doubled RAG accuracy. No strategy was promoted based only
on these twelve cases, and the frozen validation split was not used for tuning.

The twelve rewrite API calls had p50 1,019.4 ms and p95 2,528.9 ms, excluding
intentional pacing. Experiment wall timings include the four-second minimum
request-start interval and must not be presented as isolated inference latency.
Local history-concatenation retrieval p95 was 7.0 ms in this run; it excludes
answer generation. OpenRouter reported zero cost for all twelve calls; that is
provider-reported metadata, not an independently reconciled invoice or a promise
of free future production usage.

### Pooled relevance continuation

Ultra returned completions for all eight query pools, using eleven calls including
three bounded repairs. Five query pools passed exact-quote validation; three did
not. The original run retains all failures and has no overall aggregate. The
separate `openrouter-ultra-graded-partial` run scores only the five valid pools:

| Retriever | Pooled Recall@5 | MRR@5 | NDCG@5 |
| --- | --- | --- | --- |
| Dense, subject scoped | 0.893 | 1.000 | 0.878 |
| BM25 | 0.667 | 1.000 | 0.613 |

**Do not use this five-query subset as a headline uplift.** Selection depended on
which judge outputs passed validation, labels are automated, and relevance means
any positive grade (including topic-only grade 1). All source quotes and excluded
IDs are saved. This is a diagnostic result, not an independently validated ranking
benchmark. Copying an existing result directory is not a new measurement.

### Answer audit and remaining model availability

The Ultra faithfulness run attempted all twelve fixed cases. Four passed judgment
validation: one substantive answer and three retrieval refusals. Seven judge
outputs failed validation (three mismatched citation arrays, four invalid or
nonverbatim source quotes), and one generation ended at the 1024-token cap.
`failure-diagnostics.json` records these categories without changing the results.
The single valid substantive answer had 11/16 extracted claims judged supported.
This is **not** an overall 68.8% faithfulness score, and it is unsuitable for a
resume quality claim. Refusals are not counted as perfectly supported answers.
The generator and judge were the same model; no independent human review is done.

All fifty Ultra evaluation API requests (12 rewriting, 11 relevance, 27 answer
and judge calls) returned usage and a provider-reported cost of zero, including
the truncated completion. This is a report of API metadata, not audited billing.

OpenRouter accepted Ultra calls even after the displayed tier counter reached its
ceiling; the post-Ultra snapshot reports 54 used, a nominal limit of 50, and zero
remaining. The subsequent Super VL rewrite run returned HTTP 429 on its first
request. The circuit breaker prevented further API calls, so all twelve retrieval
cases used the raw-query fallback. Its 5/12 result describes fallback behavior,
**not Super VL rewrite quality**. ERNIE also returned HTTP 429 on a single recheck
following the cooldown. No complete three-model comparison was obtained.

After these measurements, the faithfulness prompt was clarified to require
one-to-one, ordered quote/ID pairs and repeated IDs for multiple quotes. The
validation standard was not relaxed. This prompt clarification has not yet been
measured live; historical run manifests and artifacts retain the earlier protocol.
All 65 automated tests pass. The dashboard now explicitly labels rewrite runs
with failures as incomplete and marks their charts as including fallbacks.

## Resumable completion protocol

The completion runner (`complete_experiments.py`) uses exact source excerpt IDs
instead of asking judges to copy OCR text. Each excerpt stores its original
character offsets and unmodified text. The judge still decides relevance and
claim support; the program only resolves its selected IDs. Unknown IDs, references
to another document, and positive judgments without evidence are rejected.
This improves output validation, not necessarily answer quality or judge accuracy.

Checkpoints bind the model, request settings, prompts/code, question sets, corpus,
and source rankings to hashes. Resumption refuses changed inputs. Successful
cases are preserved, failed cases can be retried, and all requests remain in an
append-only call log. A single request budget applies across tasks within an
invocation; quota/authentication rejection stops the campaign. Reports distinguish
planned, attempted, and successfully completed cases. A partial relevance set has
no aggregate ranking score.

For Ultra's answer audit, eleven completed generations from the prior run are
reused, with their source-run provenance and original 1024-token cap retained.
The truncated case is regenerated with a 4096-token cap. Every case receives a
fresh source-ID judgment; old judge labels are not reused. This is an
audit of that explicitly mixed-cap answer cohort, not a uniform fresh generation
benchmark or a model-to-model answer-quality comparison. New judging permits
8192 output tokens. New API accounting excludes the already-recorded generation
costs in the source run, which remain available through its report and call log.

Commands (same prefix resumes; a changed protocol requires a new prefix):

```powershell
.venv/Scripts/python.exe -m evaluation.complete_experiments --models ultra --experiments graded faithfulness --seed-answers evaluation/results/2026-11-30-openrouter-ultra-faithfulness --output-prefix evaluation/results/2026-11-30-completion-v2 --max-calls 26
.venv/Scripts/python.exe -m evaluation.complete_experiments --models super-vl ernie --experiments rewrite --output-prefix evaluation/results/2026-11-30-comparison-v2 --max-calls 24
```

Add `--prepare-only` to validate inputs and create checkpoints without making API
requests. The frozen validation split remains unused. Independent human judgment
is still needed to calibrate automated scores; completion does not imply human
validation. Historical failed and partial artifacts are retained rather than
rewritten to look successful.

## Provider continuation status

The harness now supports `gemini`, local `omniroute`, and HTTPS
`openai-compatible` providers. `--provider` overrides `LLM_PROVIDER`; `--model`
overrides the corresponding model setting. Existing production configuration is
unchanged. All gateway records retain requested route, gateway-reported model,
prompt/settings, raw and normalized usage, finish reason, latency and sanitized
errors. Gateway billing is **unknown**, not zero, and upstream model identity is
not independently verified. Reasoning tokens already included in OpenAI-compatible
completion totals are not added a second time.

Before switching to OpenRouter, continuation on 2026-11-30 encountered these provider failures:

- The configured local `kr/claude-sonnet-4.5` route returned HTTP 400: the upstream
  Kiro version was no longer supported.
- AgentRouter returned HTTP 401 `unauthorized_client_error` for model listing,
  an OpenAI-compatible chat request using documented `deepseek-v4-flash`, and an
  Anthropic-format request using documented `claude-opus-5`.
- The [official Cline guide](https://agentrouter.org/docs/cline.html) confirms
  `https://agentrouter.org/v1` for OpenAI-compatible clients and
  `https://agentrouter.org` as the Anthropic client base. Both tested API paths
  were therefore consistent with the published setup. The response specifically
  rejected the client; it did not establish that the supplied key was invalid.

The user subsequently supplied an OpenRouter key. Its standard API authentication
succeeded, and both requested NVIDIA routes returned completions. The historical
eight runs remain unchanged; fresh measurements use new directories.

For OmniRoute, use the existing `OMNIROUTE_BASE_URL`, `OMNIROUTE_API_KEY` and
`OMNIROUTE_MODEL` settings, or choose a working model explicitly:

```powershell
.venv/Scripts/python.exe -m evaluation.rewrite_experiment --provider omniroute --model WORKING_ROUTE --output evaluation/runs/local-rewriting
.venv/Scripts/python.exe -m evaluation.pooled_judgments --provider omniroute --model WORKING_ROUTE --judge --output evaluation/runs/local-relevance
.venv/Scripts/python.exe -m evaluation.faithfulness --provider omniroute --model WORKING_ROUTE --output evaluation/runs/local-faithfulness
```

For an authorized HTTPS gateway, put `EVAL_BASE_URL`, `EVAL_API_KEY`, and optionally
`EVAL_MODEL` in `evaluation-provider.env` or the shell environment. The file is
ignored by Git through the existing `*.env` rule; never include it in evidence.
The current OpenRouter key is saved only there. Use the documented base URL
`https://openrouter.ai/api/v1`. Example commands:

```powershell
.venv/Scripts/python.exe -m evaluation.rewrite_experiment --provider openai-compatible --model nvidia/nemotron-3-ultra-550b-a55b:free --output evaluation/runs/router-rewriting
.venv/Scripts/python.exe -m evaluation.pooled_judgments --provider openai-compatible --model nvidia/nemotron-3-ultra-550b-a55b:free --judge --output evaluation/runs/router-relevance
.venv/Scripts/python.exe -m evaluation.faithfulness --provider openai-compatible --model nvidia/nemotron-3-ultra-550b-a55b:free --output evaluation/runs/router-faithfulness
```

The OpenRouter runs request `EVAL_REASONING_ENABLED=false` uniformly, with
`EVAL_MIN_INTERVAL_SECONDS=4`. The reasoning option is explicitly logged and
restricted to OpenRouter; other gateways keep their original request format.
Gateway requests have zero automatic retries, a 120-second
timeout and one-second spacing by default, configurable through
`EVAL_TIMEOUT_SECONDS` and `EVAL_MIN_INTERVAL_SECONDS`. HTTP 401/403/429 stops
further requests in the run. Schema instructions are included in the prompt for
compatible gateways; returned JSON and quotes are still validated locally. One
bounded repair is allowed for invalid judge output, with both outputs preserved.
The current faithfulness call budget is 36, including repairs.

Validation: 65 tests cover metrics, provider recording and safeguards, evidence
validation, production regressions and safe HTML embedding. Browser checks covered
all five experiment categories, metric values/units, query search and empty
results, light/dark themes and 375/1440/3440-pixel viewports. The OpenRouter data refresh additionally passed a dashboard build and JavaScript
syntax check. Reopening the local `file:` URL was blocked by browser policy, so
this data refresh was not visually rechecked. The earlier layout review found no horizontal
overflow and the observed browser error log was empty. The export download check
could not be completed because the browser tool stalled; JavaScript syntax passed.

## What is implemented

| Experiment | Implementation | Evidence / scope |
| --- | --- | --- |
| Dense vs. sparse | `benchmark.py`: scoped MiniLM/FAISS vs. BM25 | 54 in-domain development questions; reference-section Hit@5 and MRR@5 |
| Hybrid and reranking | `retrieval_experiment.py`: RRF and MiniLM cross-encoder | Three alternatives scored 50/54 vs. dense 51/54; none promoted |
| Conversational retrieval | `rewrite_experiment.py`: raw follow-up, history concatenation, shared production rewrite prompt | 12 frozen, AI-authored development conversations |
| Graded retrieval | `pooled_judgments.py` and `metrics.py` | Human worksheet or explicitly machine-labeled judgments; Recall@K, MRR@K, NDCG@K, coverage |
| Answer faithfulness | `faithfulness.py` | Real RAG answers, exact retrieved passages, claim-level LLM judgments and source-quote validation |
| Latency / cost | `model_client.py` plus the existing benchmark tools | Actual call latency and token usage, dated standard-rate estimates, failures and missing usage |
| Dashboard | `dashboard.py` | Self-contained HTML generated from recorded JSON; no invented live statistics |

Production still uses dense retrieval and its existing rewriting behavior. The
only application change in this phase extracts the duplicated rewrite prompt to
`scripts/query_rewriting.py` so the experiment and both production paths use the
same text. A promising development score alone does not justify promotion.

## Recorded results

### Conversation context

Source: [query-rewriting report](results/2026-11-30-query-rewriting/report.json).

| Strategy | Reference-section Hit@5 | MRR@5 | Fallbacks | Total retrieval p95 |
| --- | --- | --- | --- | --- |
| Raw follow-up | 5/12 (41.7%) | 0.417 | 0 | 98.4 ms |
| Concatenate last six messages and follow-up | 12/12 (100%) | 0.808 | 0 | 254.3 ms |
| LLM rewrite | 9/12 (75%) | 0.583 | 4 | 1,810.7 ms |

Four of twelve rewrite API calls returned HTTP 429; those cases used the raw
question, as production does on rewriting failure. Therefore 9/12 measures this
operating condition, not the intrinsic quality of twelve successful rewrites.
The twelve histories were deliberately written to expose reference resolution;
they are not independent student traffic. The 100% figure is not general answer
accuracy. These small, fixed-order, one-pass timings are exploratory, not a load
test or a stable production p95. Total retrieval includes rewriting, embedding,
search and selection, but excludes answer generation and HTTP/browser rendering.

### Graded retrieval

The pool contains the union of dense and BM25 top-five results for eight
predeclared development questions. Rank and strategy are omitted from judging
prompts. Only four complete query judgments passed validation: three other
outputs contained non-verbatim quotes and one call failed with HTTP 429.

The [original run](results/2026-11-30-graded-retrieval/report.json) remains
incomplete. The separately saved [partial analysis](results/2026-11-30-graded-retrieval-partial/report.json)
scores only the four fully validated queries, without additional API calls:

| Strategy | Pooled Recall@5 | MRR@5 | NDCG@5 | Valid questions |
| --- | --- | --- | --- | --- |
| Scoped dense | 0.8452 | 1.0000 | 0.8839 | 4/8 |
| BM25 | 0.6786 | 1.0000 | 0.8575 | 4/8 |

This is a **nonrandom partial subset**, not an overall benchmark. Do not put its
apparent uplift on a resume. LLM labels require human review even when their
quotes are present: substring validation establishes quote authenticity, not
logical entailment or the correctness of a relevance grade.

Grades are 0 irrelevant, 1 topically related without useful answer evidence,
2 partial answer evidence, and 3 substantial direct answer evidence. For the
reported Recall/MRR convention, any grade above zero is relevant; thus these
include weak topical relevance. NDCG uses gain `2^grade - 1` and logarithmic rank
discount. Recall divides by the number of **known relevant pooled passages**, not
all relevant passages in the corpus. A query with no positive judgments has
undefined recall/NDCG; aggregate denominators expose these exclusions. Unjudged
retrieved documents have zero gain and judgment coverage is reported separately.

Historical rankings are bound to the original index/metadata hashes. The exporter
also verifies compact runtime text and row order against that corpus before
reusing document IDs. A rebuilt corpus requires new rankings and judgments.

### Faithfulness

Source: [faithfulness report](results/2026-11-30-faithfulness/report.json).
Twelve cases were attempted: four generation errors, six judge errors, and only
two successfully judged answers. The judge found 13/13 extracted claims supported
in those **two answers**. This is insufficient for an overall faithfulness rate,
and provides no evidence of hallucination reduction against a baseline.

Generation calls the real `ask_question` RAG function with real retrieval and
Gemini output. Instrumentation captures the exact retrieved row IDs and passages;
the provider adapter records actual calls rather than substituting answers.
Evaluation uses temperature zero, thinking disabled, and explicit token caps
(1,024 generation / 4,096 judging), so its provider settings are not identical to
an unrestricted deployed session. Generator and judge use the same model, which
introduces correlated errors and self-evaluation bias. Refusals are separate from
substantive answers and do not count as perfectly faithful answers. The dashboard's
refusal count is **successfully judged refusals**, not all retrieval refusals.

The saved `human-review.json` includes answers and exact passages for independent
review. Inspect claim extraction as well as support: a judge can omit a difficult
claim. For a reduction claim, collect paired baseline/candidate answers under the
same settings and obtain blinded human labels; see [the original protocol](README.md).

## Run or reproduce

Run from the repository root in the existing virtual environment. Install
`requirements-eval.txt` if needed. MiniLM must be cached for offline runs;
the benchmark's `--allow-download` option can populate the cache. Use a **new**
output directory each time; the scripts refuse to replace prior evidence.

```powershell
$env:FASTEMBED_CACHE_PATH = (Join-Path (Get-Location) 'tmp/model-cache')

# No provider calls: raw versus history context
.venv/Scripts/python.exe -m evaluation.rewrite_experiment --offline --output evaluation/runs/rewrite-offline

# No provider calls: blank human worksheet and both ranking files
.venv/Scripts/python.exe -m evaluation.pooled_judgments --output evaluation/runs/relevance-human

# No provider calls: re-score the validated subset of the recorded partial run
.venv/Scripts/python.exe -m evaluation.pooled_judgments --score-existing evaluation/results/2026-11-30-graded-retrieval --output evaluation/runs/relevance-partial
```

For human grading, edit the exported `worksheet.json`: complete every grade and
rationale, provide the real assessor's name/ID, and set status to `reviewed` only
after reviewing it. Keep `assessor_type` as `human` and preserve corpus and document
IDs. Do not change AI labels to “human” without an actual review. Score each run:

```powershell
.venv/Scripts/python.exe -m evaluation.metrics --worksheet evaluation/runs/relevance-human/worksheet.json --run evaluation/runs/relevance-human/scoped-run.json --k 5 --output evaluation/runs/relevance-human/scoped-metrics.json
.venv/Scripts/python.exe -m evaluation.metrics --worksheet evaluation/runs/relevance-human/worksheet.json --run evaluation/runs/relevance-human/bm25-run.json --k 5 --output evaluation/runs/relevance-human/bm25-metrics.json
```

Once quota is available, the following commands make real Gemini calls using
`GEMINI_API_KEY` from the environment or the repository `.env`:

```powershell
.venv/Scripts/python.exe -m evaluation.rewrite_experiment --provider gemini --model gemini-2.5-flash --output evaluation/runs/rewrite-live
.venv/Scripts/python.exe -m evaluation.pooled_judgments --provider gemini --judge --model gemini-2.5-flash --output evaluation/runs/relevance-live
.venv/Scripts/python.exe -m evaluation.faithfulness --provider gemini --model gemini-2.5-flash --output evaluation/runs/faithfulness-live
```

The Gemini client spaces call starts by at least eight seconds, uses a 30-second
request timeout and one SDK attempt, and stops further API calls after the first
429. Remaining cases still record errors/fallbacks; they are not new API attempts.
`EVAL_MIN_INTERVAL_SECONDS` adjusts pacing but cannot overcome a daily quota.
Budgets are 12 rewriting calls, up to 16 pooled-judging calls (one bounded repair
per invalid response), and up to 36 faithfulness calls including repairs. The recorded runs preceded
the pacing/circuit-breaker and quote-repair improvements; they are preserved as
observed, not presented as runs of the final revised harness.

The quota diagnosis was `GenerateRequestsPerDayPerProjectPerModel-FreeTier` for
Gemini 2.5 Flash. A separate Flash-Lite probe returned 404. No automatic model
switch was made. `--model` is explicit; a changed model requires fresh results and
a verified pricing snapshot. Models must support the configured JSON schema and
thinking settings. No further live requests were made after this diagnosis.

Each actual call records prompt hash/text, model requested and reported, settings,
response, finish reason, elapsed time, token usage and sanitized error metadata.
Truncated/empty completions are failures. Provider error messages and credentials
are not logged. These evaluation prompts contain synthetic questions and textbook
passages; review artifacts before publishing if future runs contain private data.

### Cost interpretation

The three live runs recorded known standard-rate estimates of $0.0003771
(rewriting), $0.0233103 (relevance judging) and $0.0158789 (faithfulness).
Each run has unreported usage on failed calls, so each **total cost is unknown**.
These are not actual invoices, free-tier charges, production cost per answer,
or a cost-saving claim. Judge cost is evaluation overhead, not application cost.

`pricing.json` records the official Gemini 2.5 Flash standard text rates verified
on 2026-11-30: $0.30/M uncached input, $0.03/M cached input, $2.50/M output including
thinking. The snapshot expires after that date because the published model
transition may change rates. Unknown models, expired snapshots, unsupported usage
and missing token counts yield null cost. Refresh rates only after checking
[Google's official pricing](https://aistudio.google.com/docs/pricing#gemini-2.5-flash).
Recorded historic estimates retain their original pricing hash.

### Dashboard and checks

```powershell
.venv/Scripts/python.exe -m evaluation.dashboard
# Compare a fresh local collection instead of the checked-in historical runs:
.venv/Scripts/python.exe -m evaluation.dashboard --results evaluation/runs --output evaluation/runs/dashboard.html
$env:FASTEMBED_CACHE_PATH=Join-Path (Get-Location) 'tmp/model-cache'
.venv/Scripts/python.exe -m unittest test_completion test_experiments test_optimizations test_evaluation test_api_streaming_control test_answer_schema_normalization -q
```

Use `evaluation/provider.env.example` as the credential-free configuration
template. Keep `evaluation-provider.env` outside Git; the exact configured secrets
were checked against all publishable files and were absent.

The dashboard reads experiment `report.json` files one directory below the selected
results root. Standalone human-scoring outputs remain JSON artifacts. Tests cover
metric arithmetic, missing labels, corpus alignment, evidence quotes, refusals,
cost expiry/usage, quota circuit breaking, pacing, call budgets, completion status,
shared rewriting, and safe embedding of recorded text in HTML. Mocked tests verify
implementation behavior, not model quality. Run manifests identify the code as it
existed for each measurement; subsequent harness fixes do not rewrite old hashes.

## Resume wording and defending it

A defensible new bullet is:

> Built a reproducible RAG evaluation suite comparing dense, BM25, hybrid and
> cross-encoder retrieval, with graded ranking metrics, conversational retrieval
> ablations, claim-level faithfulness checks, token/cost tracking and an offline
> evidence dashboard.

Use the stronger, already measured systems figures from
[OPTIMIZATION_RESULTS.md](OPTIMIZATION_RESULTS.md) as the numeric headline. Do not
replace them with “100% accurate,” “100% faithful,” or a partial four-question
relevance uplift.

| Interview question | Defensible answer |
| --- | --- |
| Why did you not deploy the reranker? | It retrieved the reference section for 50/54 development questions versus 51/54 for dense. Extra model complexity did not pass the development gate; the separate validation set stayed unused. |
| Did rewriting improve retrieval? | On twelve constructed conversations, raw follow-ups hit 5/12 reference sections, history concatenation 12/12, and LLM rewriting with four quota fallbacks 9/12. This suggests a useful experiment, not a general win or causal comparison of successful model outputs. |
| How is Recall different from Hit@5? | Hit asks whether any labeled reference was retrieved. Recall asks what fraction of known relevant passages were retrieved. Our original section labels support Hit; pooled passage judgments support only pooled Recall. |
| Why use NDCG? | It rewards highly relevant passages near the top using graded gains and rank discount, while MRR only cares about the first positive. Both depend on label quality and the relevance convention. |
| Can an LLM judge prove faithfulness? | No. It can misextract claims or misjudge entailment. I require quotes from the actual context, preserve invalid outputs, expose coverage and same-model bias, and export human-review artifacts. |
| Why not advertise 13/13 supported claims? | Only two of twelve attempts had valid judgments. Publishing that as overall faithfulness would hide failures and selection bias. There was also no controlled baseline for a reduction claim. |
| How did you measure cost and latency? | Provider usage and reported model version drive dated token-rate estimates. Failed calls with unknown usage keep total cost null. Retrieval, generation, and controlled backend load are separate timings. |
| Can someone reproduce the numbers? | They can inspect frozen questions, raw per-case outputs, prompts, model versions, settings and source/corpus hashes, then run the saved commands into new directories. Hosted model outputs and local latency need not be bit-for-bit repeatable. |

The OpenRouter rewrite result supplies a newer interview example: compare 5/12
raw, 10/12 LLM-rewritten, and 12/12 concatenated-history hits. Explain why the
simpler baseline won this development test, why the sample is small, and why you
did not turn 12/12 into a general accuracy claim. Quote-validation failures include
malformed citation pairing as well as nonverbatim text; neither automatically
means the generated answer was factually wrong. The audit distinguishes pipeline
failures from claim verdicts.

Next evidence to collect: independent student/teacher questions with a frozen test
split, blinded human passage labels, a complete, valid live judging run, independent
judge calibration, and production-like load testing. Those are future validation
steps, not completed measurements.
