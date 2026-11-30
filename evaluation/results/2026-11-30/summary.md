# Local retrieval diagnostic

Dataset: AI-authored corpus-informed development diagnostic; not held out or human validated

Reference-section matches are not answer accuracy or exhaustive relevance judgments.

| Strategy | Reference-section Hit@5 | MRR@5 | OOD rejected |
| --- | --- | --- | --- |
| unfiltered | 51/54 (94.4%) | 0.784 | 11/12 |
| legacy | 51/54 (94.4%) | 0.784 | 11/12 |
| scoped | 51/54 (94.4%) | 0.784 | 11/12 |
| bm25 | 48/54 (88.9%) | 0.725 | 0/0 |

Single-client warm local timings; excludes LLM, HTTP and UI.

| Stage | Samples | p50 ms | p95 ms | Max ms |
| --- | --- | --- | --- | --- |
| embedding_ms | 330 | 25.473 | 147.302 | 227.834 |
| faiss_ms | 330 | 0.355 | 3.695 | 23.847 |
| retrieval_ms | 330 | 30.766 | 167.849 | 238.172 |

Raw results, environment, code/model/corpus hashes and startup times are in report.json.
No LLM calls were made. OOD rejection is a retrieval-gate result, not a hallucination measurement.
