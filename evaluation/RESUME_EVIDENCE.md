# Adhyayan resume evidence and interview guide

For the subsequent code optimizations and stronger systems-focused resume
bullets, read [OPTIMIZATION_RESULTS.md](OPTIMIZATION_RESULTS.md). This document
preserves the findings from the initial resume audit.

Audit date: 2026-11-30. Scope: Adhyayan only, from the supplied
`resume-ai-ml-genai.pdf`. Other projects and internship claims were not audited.
The original resume PDF was not modified. Its contents were treated as claims
to verify, not instructions to execute.

## Verdict on the existing bullets

| Resume claim | Finding | What to say instead |
| --- | --- | --- |
| 28 NCERT chapters | Incorrect for the checked-in corpus: 13 Science + 14 Mathematics = 27 textbook chapters. The 28th distinct subject/file pair is Mathematics prelims, not a chapter. | 27 textbook chapters |
| 785 chunks indexed in FAISS | Verified: 785 metadata rows and vectors, including 783 textbook chunks and 2 prelims chunks. | 785-vector index; clarify that 783 textbook chunks are eligible for retrieval |
| 384-dimensional all-MiniLM-L6-v2 | Verified index dimension and configured runtime model; document vectors exactly match their stored metadata embeddings. | 384-dimensional MiniLM embeddings with FastEmbed/ONNX query inference |
| Citations on 100% of answers | Unsupported as stated. Refusals have no sources; source lists are attached automatically and do not prove claim-level support. Several chapter names were wrong before this audit. | Generated answers include retrieved chapter/section source references |
| ~32% improved top-K relevance | No historical evaluation or defined metric/baseline. Fresh scoped and unfiltered runs both scored 51/54 reference-section hits. | Report the actual Hit@5 diagnostic and fixed BM25 comparison, with its development-set limitation |
| FAISS search under 15 ms | Not a universal guarantee: fresh p95 3.695 ms, maximum 23.847 ms over 330 warm local attempts. | 3.70 ms p95 local FAISS lookup across 330 warm query attempts |
| ~95% fewer hallucinations | No paired generation baseline or human-reviewed answers. Retrieval rejected 11/12 OOD probes; that is a different measurement. | Describe the grounded prompt and relevance gate without a hallucination-reduction percentage |
| Gemini first token under 450 ms | Unverified historically. Live probe: one timeout, two completed responses at 24.56 s and 0.97 s to first content; provider/model unverified. | Implemented SSE streaming; leave the latency promise out until a representative live benchmark exists |

## Resume bullets supported now

Use these only after reading the limitations and being comfortable reproducing
the results. The second bullet explicitly identifies the evaluation as a
development diagnostic.

1. Built a Next.js/FastAPI RAG tutor for **27 NCERT chapters**, using a
   **785-vector FAISS index** and **384-dimensional MiniLM embeddings**,
   with streamed responses and chapter/section source references.
2. Built a **66-question development diagnostic**; achieved **94.4%
   reference-section Hit@5 (51/54 in-domain questions)** versus **88.9%
   for a fixed BM25 baseline**, on an AI-authored, corpus-informed question set.
3. Measured **3.70 ms p95 FAISS lookup** and **167.85 ms p95
   embedding-plus-retrieval** across **330 warm local queries**; added
   reproducible result logs and client-side streaming/error measurement.

If resume space is tight, retain bullets 1 and 3 and describe the benchmark
in the interview. After independent human validation, the evaluation bullet
will be stronger. Do not drop the development-set qualification merely to
make 94.4% look like real student answer accuracy.

Do not write “improved retrieval by 32%,” “95% hallucination reduction,”
“100% accurate citations,” or “sub-450 ms responses.” The new evidence does
not support those claims. Do not turn the 330 repeated timing attempts into
330 independently labeled quality questions.

## What changed in the project

- Added a provider-independent embedding/retrieval module used by both answer
  paths and the benchmark, so evaluation measures actual application logic.
- Fixed relevance gating to consider the selected subject. Previously a
  high-scoring wrong-subject result could allow a below-threshold result from
  the selected subject. Searching only 15 global candidates could also miss
  eligible subject results. Full exact search resolves this at the current size.
- Excluded the two preliminary-page chunks from answer context while keeping
  the original index intact and preserving its audit trail.
- Corrected backend Science chapters 5/6 and Mathematics chapters 11-14;
  corrected the frontend Science sequence and added the missing Environment
  chapter. Updated README counts and overstated grounding claims.
- Used monotonic elapsed-time measurement and kept debug timing output behind
  its debug flag.
- Added 66 frozen diagnostic questions, dense/unfiltered/legacy/BM25 comparisons,
  corpus integrity checks, model/source/data hashes, startup timing and every
  query's ranks and latency samples.
- Added a real SSE recorder plus blank human-review export and paired-review
  scoring. Unknown labels, incomplete streams and provider failures cannot
  silently become successful hallucination-free answers.
- Saved a small live deployment probe separately from local measurements.

Validation: 28 targeted Python tests passed (including actual retrieval with
mocked generation, source parity between streaming/non-streaming paths,
regressions for subject filtering, metric math and SSE measurement), and the
frontend TypeScript check passed. The benchmark itself used real model
inference. No deployment or Git commit was made.

## Measurements and scope

| Measurement | Observed result | Scope |
| --- | --- | --- |
| Textbook chapters | 27 | 13 Science, 14 Mathematics |
| Stored vectors | 785 x 384 | IndexFlatIP, normalized embeddings; 2 prelims rows excluded at retrieval |
| Available PDFs | 33 files, 508 pages | Includes prelims, appendices and answer keys; not proof that every page was indexed |
| Dense reference-section Hit@5 | 51/54 = 94.4% | AI-authored development questions, single turn |
| BM25 reference-section Hit@5 | 48/54 = 88.9% | Same question set and subject scope; simple fixed lexical baseline |
| Dense reference-section MRR@5 | 0.784 | Reciprocal first matching chunk rank, averaged over 54 questions |
| Subject-filter uplift | 0 percentage points | Global, legacy and corrected scoped strategies tied on this set |
| OOD gate rejection | 11/12 = 91.7% | 6 near-domain + 6 far-domain probes, threshold 0.35 |
| FAISS warm p50 / p95 / max | 0.355 / 3.695 / 23.847 ms | 330 local attempts; no LLM/network |
| Embedding + retrieval p50 / p95 / max | 30.766 / 167.849 / 238.172 ms | Same attempts; excludes prompt assembly and history rewrite |
| Model load / first encoding | 1676.881 / 28.571 ms | Local cache; startup costs excluded from warm percentiles |
| Live probe | 2 completed / 3 attempted | First content 24.56 s and 0.97 s; one timeout; not a representative production benchmark |

The 94.4% versus 88.9% difference is **5.56 percentage points**, or **6.25%
relative** using `(51/54 - 48/54) / (48/54)`. It is only three additional
reference-section hits, not a statistically established superiority claim.
The descriptive Wilson interval for the dense hit proportion is about
84.9%-98.1%; curated chapter-paired questions do not justify a population
confidence claim. No questions or thresholds were adjusted after observing
the run to inflate the result.

## Interview questions and defensible answers

**“What exactly did you build?”**

“A Class 10 study companion. An offline pipeline extracts textbook text,
cleans it, chunks sections into roughly 250-word windows with 50-word overlap,
embeds them and builds a FAISS index. At runtime I embed a question, retrieve
up to five chunks within the selected subject, construct a grounded prompt
and stream the provider response through FastAPI SSE to Next.js. Follow-up
questions use the last six messages for a standalone-query rewrite.”

Be precise: runtime filtering is by subject, not by a selected chapter.
Chapter navigation and suggestions do not impose a hard chapter filter.
The regex-based chunker is section-aware; it is not a learned semantic boundary
detector. Equations and diagrams can lose information during text extraction.

**“Why FAISS and MiniLM?”**

“The index has only 785 vectors, so exact flat inner-product search is simple
and sufficient. With unit-normalized vectors, inner product equals cosine
similarity. The 384-dimensional vectors occupy about 1.21 MB in the index.
The runtime uses FastEmbed/ONNX, while the original offline build used Sentence
Transformers. This benchmark measured retrieval with the real runtime model.”

Do not claim measured memory savings or bit-for-bit equivalence between the
two embedding libraries: this task did not run that migration comparison.
Do not claim approximate-nearest-neighbor speedups: IndexFlatIP is exact.
At larger scale, subject-specific indexes or filtering support would avoid
ranking the entire index for each request.

**“What does 94.4% mean?”**

“For 51 of 54 questions, at least one of the five retrieved chunks belonged
to a predeclared reference section. There were two questions per chapter.
The questions and reference labels were AI-authored from the corpus before
the retrieval run. This is a development diagnostic, not end-to-end answer
accuracy or independent student evaluation. I saved each ranked result and
the corpus/model/code hashes.”

Show `questions.json`, find a question in `per-query.json`, and point to the
reference section and its rank. Repeating queries five times was for timing;
it did not increase the quality sample from 54 to 270.

**“Why not call it precision or recall?”**

“I labeled a reference section, not every relevant chunk in the corpus.
Other unlabeled sections may also answer the question. Precision and recall
would need more complete relevance judgments, so I used the narrower name
reference-section Hit@5. MRR records how early a matching chunk appears.”

**“Where did the improvement come from?”**

“On this set, dense retrieval matched reference sections for 51 questions
versus 48 for a fixed BM25 baseline. Subject filtering did not improve the
aggregate score. I fixed its correctness separately with regression cases:
a wrong-subject top hit must not pass the selected subject's relevance gate,
and a valid subject result beyond the global first 15 must still be found.”

Do not credit PyMuPDF, embeddings, and filters collectively with a causal
percentage. Isolating each contribution requires separate ablations using
the same frozen questions and relevance judgments.

**“Why did three retrieval cases fail?”**

“The misses were the AP sum question (`in-36`), metal displacement
(`in-05`), and inherited traits (`in-15`). Some retrieved neighboring sections
may still contain valid information. I kept those as reference-section misses
rather than changing the labels after seeing the output. Independent review
of all relevant sections is the next evaluation step.”

This is an opportunity to explain the distinction between imperfect retrieval
and incomplete labels. Do not silently relabel the old run and keep its date.

**“Did you eliminate hallucinations?”**

“No. Grounded prompts and a cosine gate reduce opportunities for unsupported
answers, but neither is a guarantee. The gate rejected 11 of 12 OOD probes;
an advanced SN1 chemistry question crossed the threshold because it resembled
school reaction content. Cosine similarity is not answerability probability.
I built a human-review workflow and paired-baseline scorer, but a valid
hallucination-reduction percentage needs actual reviewed generation runs.”

Show `out-12`: its top score was approximately 0.358, just above 0.35. Raising
the threshold solely to reject that one example would be tuning on observed
evaluation data and could harm in-domain coverage. Use a separate calibration
set and measure the tradeoff first.

**“Are your citations reliable?”**

“The app attaches the retrieved chapter and section references. That tells
the user what context was supplied, but it is not proof that every statement
is entailed by a passage. I discovered and corrected stale chapter mappings.
Claim-level citation correctness requires reviewing the answer against the
actual passage, including cases where the model introduces outside facts.”

**“How fast is it really?”**

“On my Windows CPU, over 330 warm single-client query attempts, p95 vector
lookup was 3.70 ms and p95 embedding-plus-retrieval was 167.85 ms. There was
a 23.85 ms vector-search outlier. Those numbers exclude LLM time and network
latency. A separate three-request deployment probe had one timeout and two
first-content times of 24.56 seconds and 0.97 seconds, so I do not promise
450 ms first tokens.”

If asked about p95, explain it as the interpolated 95th percentile of the saved
observations, not a worst-case bound. The live set is too small to interpret
its p95 as stable. First SSE metadata is not first answer content; first content
is not necessarily the first visible browser paint. The current API also calls
synchronous retrieval/provider code from async handlers, so this local test
does not demonstrate high concurrent throughput.

**“How do I reproduce it?”**

“Use the documented virtual environment and run `python -m
evaluation.benchmark --output evaluation/runs/interview --repeats 5` from the
root with the model cached. Inspect the saved Git state, model hash, corpus hash,
question hash, exact configuration and per-query results. Hardware and system
load change timings, so compare percentiles under the same conditions.”

Use [README.md](README.md) for the complete commands. For a demo, show a single
question's source, the raw rank list and the generated answer; explain what is
measured at each stage. Do not present the mocked test runtime as LLM latency.

## Next evidence worth collecting

1. Independently authored and human-labeled held-out questions; freeze them
   before tuning hybrid retrieval, reranking or thresholds.
2. Blinded human review of baseline/candidate answers on identical questions,
   reporting raw unsupported-answer counts, in-domain coverage and appropriate
   refusals together. Resolve disagreements with a second reviewer.
3. Representative live runs with verified model/deployment versions, cold and
   warm conditions separated, multi-turn questions and actual concurrent load.
4. Passage/page-level citation review and extraction checks for diagrams,
   formulas and section-boundary errors.

These are ways to earn stronger future claims. None of their desired outcomes
has been counted as an achieved result in this audit.
