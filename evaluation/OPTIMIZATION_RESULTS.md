# Measured backend improvements and resume wording

2026-11-30. These changes improve the actual application while preserving the
original benchmark and source snapshots. They have been tested locally, not
deployed. The live app is not yet running these edits.

## Results worth using

The final paired run is
[`results/2026-11-30-performance-final/report.json`](results/2026-11-30-performance-final/report.json).
The earlier exploratory run is also retained in `2026-11-30-performance`;
the final run occurred after the remaining API and artifact-integrity edits,
without the cross-encoder experiment running concurrently. This was a final
verification run, not repeated searching for the fastest observation.

| Metric | Original | Updated | Interpretation |
| --- | --- | --- | --- |
| Loaded metadata file | 7,628,597 bytes | 990,941 bytes | **87.0% smaller runtime metadata payload** |
| Retained Python metadata objects | 11,694,708 bytes | 1,835,058 bytes | **84.3% less metadata object memory** |
| Peak Python allocations during metadata load | 30,647,320 bytes | 4,098,276 bytes | **86.6% reduction**; excludes native model memory |
| Metadata-load p95 | 241.30 ms | 13.18 ms | **94.5% lower**, 30 alternating filesystem-warm loads per implementation |
| Streaming chat throughput in controlled load test | 2.35 requests/s | 17.90 requests/s | **7.63x**, with eight concurrent requests and a fixed 400 ms fake provider |
| Health-check p95 during streaming load | 3463.03 ms | 5.76 ms | Event loop remains responsive during blocking chat work |
| Streaming chat completion p95 in that test | 3558.28 ms | 454.05 ms | Scheduling improvement, not real model latency |
| Non-streaming throughput in controlled test | 2.46 requests/s | 19.05 requests/s | **7.74x**, same controlled workload |
| Health-check p95 during non-streaming load | 3186.24 ms | 4.45 ms | Same scheduling fix applies to both answer paths |

There were zero HTTP/terminal-event failures among the final test's 96 chat
requests and 96 health checks, across baseline and candidate arms. This is a
test result, not a production error-rate or availability guarantee.

The exploratory run also improved streaming throughput from 2.42 to 17.42
requests/s (7.20x) and health-check p95 from 3219.66 to 6.36 ms. Keep both runs
available to demonstrate repeatability and normal measurement variation.

## Resume bullets

For a backend or AI systems internship, these are stronger evidence than
advertising 785 vectors as scale or using a small synthetic accuracy figure:

> Refactored blocking FastAPI chat/SSE handlers to use worker threads,
> increasing throughput **7.6x** and reducing health-check p95 from
> **3.46 s to 5.76 ms** in an **8-client controlled load test with a simulated
> provider**.

> Removed duplicate embedding arrays from runtime metadata, reducing its
> payload **87%** and metadata-load p95 **94.5%**, while preserving all **785
> records** and adding index checksum validation.

Pair these with one short product bullet about the 27-chapter RAG tutor.
The simulated-provider qualification belongs in the first bullet, not only
in interview notes. Do not claim 7.6x Gemini throughput, 94.5% faster full
startup, 84.3% lower total app RAM, or 87% smaller deployment images.

If a job prioritizes ML evaluation over backend engineering, describe the
retrieval ablation and its negative result as an engineering decision rather
than a fabricated relevance improvement.

## What changed and why it works

**Blocking work moved off the async event loop.** The old `async def chat`
called synchronous embedding/provider code directly. Its `async` streaming
wrapper also advanced the blocking provider iterator on that same event
loop. An async keyword does not make blocking operations nonblocking.

The route is now synchronous, so FastAPI executes it in a worker thread.
Its stream iterator is also synchronous, so Starlette advances it through
the thread pool. The async health route can run while a chat waits on the
provider. The underlying worker pool is bounded; this is not unlimited
concurrency, CPU parallel speedup, or a rate-limit bypass.

**Only runtime-needed metadata is loaded.** Each JSON record previously
contained 384 floating-point embedding values already stored in FAISS.
Those Python floats/lists consumed parse time and heap space while the
application never used them. A compact artifact preserves subject, chapter,
section, chunk ID and text in exactly the same row order; FAISS remains the
source of document vectors. This is a representation change, not lossy
text compression, quantization or dropped content.

The artifact builder checks every stored embedding against its FAISS row
before stripping duplicates. The resulting file includes the index SHA256;
the runtime validates that hash, schema and row count. The offline index
builder writes the runtime artifact automatically. The large archival JSON
is intentionally still available for old tools and evidence, so total
repository/container bytes are not reduced by this percentage.

**Failures have explicit outcomes.** A stream that unexpectedly exhausts
without `done` or `error` now emits an error. The first terminal event ends
the stream. Non-streaming provider exceptions become HTTP 500 instead of
successful-looking answer strings. Both provider adapters accept explicit
I/O timeout and retry settings (`LLM_TIMEOUT_SECONDS=30`,
`LLM_MAX_RETRIES=1`). Those are SDK operation budgets, not a total wall-clock
deadline across query rewrite, retries and a continuing stream.

## How to defend the measurements

**“Did you make the baseline artificially slow?”**

No. `baselines/pre-optimization/api_main.py` is the actual earlier route code,
saved before editing. Both route implementations receive the same fixture
engine. That engine sleeps for 400 ms to represent blocking provider work;
the streaming variant divides the delay across initial work and five content
events. The benchmark does not sleep only in the baseline.

**“Was this just a mock unit test?”**

The provider is simulated, but HTTP and scheduling are real. Each arm starts
a separate localhost Uvicorn process using the actual old or new API source.
An HTTP client sends eight simultaneous chats and eight scheduled health
probes, over three waves, after one warmup request. The script measures client
elapsed time, checks HTTP status and verifies terminal stream events. It
does not infer response time from the configured sleep.

**“Why does throughput improve nearly eightfold?”**

The earlier route effectively serializes eight blocking requests on one
event loop: eight 400 ms waits take roughly 3.2 seconds. With worker-thread
execution, those waits can overlap. The measurement is a scheduling result
for this workload, not an acceleration of model inference. Real throughput
also depends on embedding CPU, provider quotas, connection pools and worker
limits. The absence of health-check stalls is the stronger reliability story.

**“What does the memory percentage include?”**

It is the recursively measured retained Python metadata object graph,
deduplicated by object identity. A separate tracemalloc measurement records
peak Python allocations while loading. Neither includes FAISS/ONNX native
memory or the entire application's RSS. All 785 rows and text fields compare
equal after removal of the redundant embedding field.

**“What does 94.5% faster loading mean?”**

Thirty loads of each representation alternate order, with garbage collection
between attempts and filesystem caches warm. Timing includes reading/parsing
and, for the compact path, index SHA256 validation. p95 fell from 241.30 to
13.18 ms. It does not include model download, model initialization, server
startup, cold disks, or deployment provisioning. File-size reduction is a
stable property; load timings vary with hardware and background activity.

**“How do you know concurrency did not corrupt embeddings?”**

A regression test runs eight calls on the actual shared FastEmbed model and
compares their vectors with serial results using a 1e-6 tolerance. Other
tests confirm both stream iteration and normal chat run off the async loop,
that metadata mismatches fail closed, and that failures remain failures.
This is evidence for the tested version, not a blanket thread-safety claim
for every model/provider implementation.

## Retrieval experiment: keep the negative result

The predeclared comparison used the original 54 in-domain development
questions plus the 12 OOD probes. It tested fixed BM25/dense reciprocal-rank
fusion and `Xenova/ms-marco-MiniLM-L-6-v2` cross-encoder reranking. No parameters
or labels were changed after seeing the result.

| Strategy | Reference-section Hit@5 | MRR@5 |
| --- | --- | --- |
| Existing dense | 51/54 | 0.7843 |
| Hybrid RRF | 50/54 | 0.7784 |
| Dense + cross-encoder | 50/54 | 0.7901 |
| Hybrid + cross-encoder | 50/54 | 0.7809 |

All alternatives failed the requirement to preserve Hit@5. Reranking also
added seconds of CPU time in this run. Its timing observations include normal
background activity and some overlap with regression tests, so they are not
a clean production latency estimate; the relevance regression alone was
enough to reject promotion. Model files, raw ranks and timings are preserved.
The original dense retriever remains the application default. A separate
27-question validation set was frozen but left unused because no candidate
passed development selection; do not advertise a held-out improvement.

Similarly, the 24-encode-per-setting CPU-thread pilot did not establish a
clear benefit. No thread-count optimization was shipped or credited.

## Reproduce and inspect

```powershell
.venv/Scripts/python.exe -m scripts.runtime_metadata
.venv/Scripts/python.exe -m evaluation.performance --output evaluation/runs/performance-check --concurrency 8 --waves 3
$env:FASTEMBED_CACHE_PATH = (Join-Path (Get-Location) 'tmp/model-cache')
.venv/Scripts/python.exe -m unittest test_optimizations test_evaluation test_api_streaming_control test_answer_schema_normalization -v
```

Use a new output directory. The benchmark cleans up its temporary server
processes and makes zero LLM calls. **43 targeted tests passed.** Original
audit evidence and all comparison runs remain intact. Source hashes identify
the tested files even though changes have not yet been committed.

The next evidence gap is a real deployed load test with a verified provider
configuration, not a larger synthetic percentage. Deployment and such a test
have not been performed by this optimization task.
