# Reproducible Adhyayan evaluation

The checked-in run is in [results/2026-11-30](results/2026-11-30/summary.md).
The resume audit and interview explanations are in [RESUME_EVIDENCE.md](RESUME_EVIDENCE.md).

The subsequent optimization work and stronger systems measurements are in
[OPTIMIZATION_RESULTS.md](OPTIMIZATION_RESULTS.md). The earlier audit remains
a historical baseline; its numbers are not silently replaced by new runs.

The remaining RAG experiments are implemented and documented in
[EXPERIMENTS.md](EXPERIMENTS.md), including conversational rewriting, graded
Recall/MRR/NDCG, real-answer LLM judging, token/cost recording, rerun commands and
interview explanations. Open the [offline dashboard](dashboard/index.html) to
compare the recorded runs. Live judging is partial because of quota and invalid
quotes; the dashboard retains sample sizes and failures alongside every score.
The dashboard now includes light/dark themes, metric switching and readable
question-level evidence. Gemini, local OmniRoute and HTTPS OpenAI-compatible
evaluation adapters are available; see the provider setup and access diagnosis
in [EXPERIMENTS.md](EXPERIMENTS.md#provider-continuation-status).

## Run the local benchmark

From the repository root, using the project virtual environment:

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-eval.txt
.venv/Scripts/python.exe -m evaluation.benchmark --allow-download --output evaluation/runs/my-run --repeats 5
```

The first invocation may download MiniLM into `tmp/model-cache`. Subsequent runs
can omit `--allow-download` to require the cached model. No LLM calls are made.
Fresh measurements belong in the ignored `evaluation/runs/` directory; preserve
the checked-in evidence rather than overwriting it. Python package versions,
CPU/OS, Git revision plus dirty state, code/corpus/question hashes, and model
file hashes are recorded in `report.json`. The model hash is stronger evidence
than its friendly name, because caches can change.

Outputs:

- `report.json`: corpus audit, configuration, startup costs, aggregate quality and timing.
- `per-query.json`: every strategy's ranked chunk IDs, scores and reference-section matches.
- `latency-samples.json`: every timed attempt, including repeated questions and OOD probes.
- `summary.md`: readable summary of the same results.

## What the question set establishes

`questions.json` freezes 54 in-domain questions (two per chapter) and 12
out-of-domain questions (six far-domain and six near-domain). It was authored
by an AI assistant from corpus section headings before retrieval outputs were
inspected. `build_seed.py` documents the original question-to-section mapping;
do not regenerate or edit the frozen labels to improve an existing result.

This is a **corpus-informed development diagnostic**, not independent human
evaluation, real student traffic, or a held-out test set. All questions are
single-turn. Each in-domain question names one reference section; other
sections may also contain a correct answer. This is why the harness reports
reference-section **Hit@5** and **MRR@5**, not Precision@5, Recall@5, NDCG,
answer accuracy or a universal relevance score.

- Hit@5: fraction of the 54 questions with at least one top-five chunk from
  the labeled reference section.
- MRR@5: mean of `1 / rank` of the first matching chunk, or zero for a miss.
  Repeated chunks from a section do not multiply the hit count.
- OOD rejection: fraction of the 12 probes rejected by the dense similarity
  gate before generation. It says nothing about whether a generated answer
  hallucinated or whether a prompt caused an improvement.
- Wilson intervals are descriptive binomial intervals for this sample. The
  questions are curated and clustered by chapter, so these intervals do not
  establish population-level student performance.

Four predeclared retrieval strategies use the same index and questions:

| Strategy | Definition |
| --- | --- |
| unfiltered | Global dense top five, threshold 0.35, no subject information |
| legacy | Original global top 15, threshold on the global best score, then subject filter and top five |
| scoped | Current app: exact search, textbook chapters in the selected subject, threshold on the best eligible result, top five |
| bm25 | Lexical baseline with the same subject/chapter scope, k1=1.5, b=0.75, lowercase word tokens, no stemming or stopword removal |

BM25 has no rejection calibration, so its OOD metric is not evaluated (`0/0`
in the generated table means not applicable). It is a simple fixed baseline,
not a claim that all lexical retrievers perform this way. No hyperparameter
or threshold tuning was performed using the observed scores.

At 785 vectors, searching the full flat index and selecting eligible rows is
simple and bounded. At larger corpus sizes, use per-subject indexes or a
filter-capable index instead of sorting every vector. The flat index computes
exact inner products; normalized vectors make these cosine similarities.

## Latency protocol

The model loads once and receives one warmup question. The model-load time
and first encoding are reported separately. Five repeats each encode all 66
questions in deterministic shuffled order: **330 timing observations, 54
unique in-domain quality questions**. Repeats do not increase quality sample size.

`perf_counter` measures elapsed time. FAISS timing brackets the `index.search`
call (including its immediate array preparation); retrieval timing includes
query embedding, search and row selection. It excludes prompt construction,
history rewriting, LLM generation, networking and browser rendering. Timing
is single-process, one client, local CPU, with ordinary background activity;
it is neither a throughput/load test nor a deployed latency guarantee. Report
p50/p95 and maximum, not only the fastest sample.

## Real streamed-response measurement

Start the API with your configured provider. Locally, point the application
at the downloaded cache before starting it:

```powershell
$env:FASTEMBED_CACHE_PATH = (Join-Path (Get-Location) 'tmp/model-cache')
.venv/Scripts/python.exe start_api.py
```

In another terminal, run a small probe first. This command makes real calls
and may consume provider quota; use the actual provider/model label:

```powershell
.venv/Scripts/python.exe -m evaluation.live --provider-model "gemini/gemini-2.5-flash" --limit 3 --output evaluation/runs/live-smoke
```

Once healthy, use `--repeats 3` without `--limit` for the full diagnostic.
`--endpoint` selects a deployed `/api/chat` URL. Empty histories are explicit;
follow-up rewriting needs a separate conversational experiment. Keep the
endpoint, deployment revision, region, model and load conditions in your run
notes; the script's provider/model label is operator supplied, not attested by
the API. Use a new output directory for each run.

The recorder distinguishes first SSE event (often metadata), first nonempty
answer content, full completion, refusal, HTTP/provider errors and incomplete
streams. First content is not necessarily one model token, nor does it prove
visible browser paint: the frontend may buffer or transform the response.
Success-only percentiles must always be accompanied by attempt/error counts.
If a transport exception interrupts a response, that attempt is a failure;
it does not enter successful-answer latency or source-attachment statistics.

## Measure faithfulness and citation correctness

`evaluation.live` writes actual responses and a blank `review.json`. Have a
human reviewer check each factual statement against the retrieved textbook
passages/PDF and record:

- `reviewer`: the real reviewer's name or stable ID.
- `unsupported_factual_claim`: true if any factual claim is unsupported by the
  supplied context; false only after checking. Correct outside knowledge can
  still be unsupported in a grounded-answer evaluation.
- `appropriate_refusal`: true only for a justified refusal; false for a
  substantive answer or an unjustified refusal.
- `evidence_notes`: specific source passages/pages and why the labels apply.

An attached chapter/section list is source attachment, not claim-level citation
entailment. Source correctness requires checking the actual passages. Keep
refusals and in-domain answer coverage visible so a system that refuses
everything cannot appear useful merely by avoiding unsupported claims.

```powershell
.venv/Scripts/python.exe -m evaluation.score_reviews evaluation/runs/candidate/review.json
.venv/Scripts/python.exe -m evaluation.score_reviews evaluation/runs/candidate/review.json --baseline evaluation/runs/baseline/review.json
```

For a causal improvement claim, collect paired runs with identical questions,
model/version/settings and an explicit controlled baseline (for example,
the previous prompt in a separate local checkout). Change only the intended
factor, randomize review order, blind the reviewer to the strategy, and resolve
disagreements with a second reviewer. This repository does not automatically
construct or deploy an ungrounded baseline. The scorer rejects incomplete
labels, provider failures, duplicate IDs and mismatched question pairs.
It reports response-level hallucination rates and relative reduction
`(baseline_rate - candidate_rate) / baseline_rate`; a zero baseline makes
relative reduction undefined. It does not invent ratings or manufacture 95%.

## Make the next result stronger

Before using a performance percentage as a headline achievement, collect
independently written student/teacher questions, label all relevant passages
blind to rankings, and split development from held-out testing. Include word
problems, multi-turn references, missing diagrams, ambiguous requests and
near-domain OOD questions. Freeze the test set and compare dense, BM25,
hybrid and reranking on it only after tuning on development data. A practical
next target is 150-200 independent in-domain questions plus at least 50 OOD
questions; these are collection targets, not current measured sample counts.

## Checks

```powershell
$env:FASTEMBED_CACHE_PATH = (Join-Path (Get-Location) 'tmp/model-cache')
.venv/Scripts/python.exe -m unittest test_evaluation test_answer_schema_normalization test_api_streaming_control -v
node frontend/node_modules/typescript/bin/tsc --noEmit -p frontend/tsconfig.json
```

Include the optimization tests when checking the current application:

```powershell
.venv/Scripts/python.exe -m unittest test_optimizations test_evaluation test_answer_schema_normalization test_api_streaming_control -v
```

To reproduce the paired API scheduling and metadata benchmarks, use a fresh
output path. This starts temporary localhost-only Uvicorn processes, makes no
LLM calls, and stops those processes after the run:

```powershell
.venv/Scripts/python.exe -m evaluation.performance --output evaluation/runs/performance-new --concurrency 8 --waves 3
```

The fixture substitutes a 400 ms blocking fake engine into the **actual old
and new API route code**. Eight simultaneous chats and eight scheduled health
probes exercise each streaming/non-streaming arm over three waves. This is a
controlled scheduling regression benchmark, not a production LLM load test.
The metadata benchmark includes checksum validation and uses filesystem-warm,
alternating loads. Retained/peak memory refers to Python metadata allocations,
not total application RSS. Do not run the load fixture as the production app.

After rebuilding the FAISS index, the build script automatically writes
`data/runtime_metadata.json`. To regenerate it from the archival index/metadata:

```powershell
.venv/Scripts/python.exe -m scripts.runtime_metadata
```

The converter verifies vector equality and ordering before stripping duplicate
embeddings. The runtime checks the index SHA256, schema and row count. The
larger archival `chunk_metadata.json` remains in the repository for audit and
offline tools, so the runtime-file reduction is **not** a container-image or
total-repository-size reduction.

The optional retrieval experiment compares dense, hybrid RRF, dense reranking
and hybrid reranking. It requires a cached `Xenova/ms-marco-MiniLM-L-6-v2` model
under `tmp/reranker-cache`. It is never loaded by the deployed application.

```powershell
.venv/Scripts/python.exe -m evaluation.retrieval_experiment --questions evaluation/questions.json --output evaluation/runs/retrieval-new
```

All three alternatives lost Hit@5 on development, so none was promoted. The
separately frozen 27-question validation set was left unused: no candidate
passed the predeclared development gate. Test-set scores should not guide a
retry after a failed development comparison.

Mocked tests establish implementation behavior, not model accuracy or real
provider speed. The saved benchmark uses actual MiniLM inference and FAISS.

### OpenRouter continuation

Copy `evaluation/provider.env.example` to the ignored root file `evaluation-provider.env` and supply your key there. The harness uses the documented `https://openrouter.ai/api/v1` endpoint. Select a route with `--provider openai-compatible --model MODEL_ID`. The November 30 provider checks and experiments are saved in `results/2026-11-30-openrouter-*`; see [EXPERIMENTS.md](EXPERIMENTS.md) for results, failed calls, quota limits, and interview wording.

OpenRouter-reported costs are stored separately from standard-rate estimates. A reported zero is not an inferred zero for failed calls. The explicitly logged `EVAL_REASONING_ENABLED=false` option applies only to OpenRouter. Keep it consistent when comparing model runs.

### Current completed results

`completion-status.json` lists the current completed runs: 8/8 relevance pools, 12/12 answer-audit cases (9 LLM judgments and 3 deterministic refusal controls), and 12/12 rewrite cases for each of Ultra, Super VL, and ERNIE. `model-comparison.json` contains the verified three-model comparison. Historical partial trials remain in the repository and are labeled separately in the dashboard. See [EXPERIMENTS.md](EXPERIMENTS.md) for methods, limits, and interview wording.
