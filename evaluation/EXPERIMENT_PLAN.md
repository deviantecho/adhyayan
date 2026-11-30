# Optimization experiment, 2026-11-30

The pre-optimization Python files are saved under `baselines/pre-optimization`.
Earlier result files and the 66 original questions remain unchanged.

The 27 new single-turn word/concept questions in `validation_questions.json`
were frozen before running the retrieval candidates. SHA256:
`5210823316648827651c952cfd7c27962284fdb09988d8ae73b739f5d3763b36`.
They remain AI-authored, corpus-informed diagnostics; a fresh question split
does not make them independent human evaluation. Several reference sections
overlap with the development set.

Compare dense, equal-weight BM25/dense reciprocal-rank fusion (constant 60),
dense plus MiniLM cross-encoder, and hybrid plus that same cross-encoder.
Fix dense/lexical pools at 30, rerank pool at 20, output at 5, threshold 0.35.
Use the existing 54 in-domain questions for development selection: prefer
higher MRR without losing Hit@5; prefer the simpler candidate on ties.
Run frozen validation once and do not adjust labels or parameters to improve
its result. Keep dense as production default unless validation preserves
Hit@5 and improves MRR; also disclose added latency and model memory.

Separately compare original and optimized API routes using real loopback HTTP,
8 concurrent requests, a controlled blocking 400 ms fake provider, and 8 health
probes per wave. Run 3 waves per route/strategy. This isolates event-loop
blocking; it cannot measure Gemini performance, production throughput or
user-visible deployed latency.

Compare original and compact metadata with 30 alternating filesystem-warm
loads. Preserve all 785 rows and text fields exactly, bind metadata to the
index hash, and distinguish metadata object memory from total service RSS.

The CPU-thread pilot (24 encodes per setting) showed no clear benefit over
the existing defaults; no threading speedup will be claimed or shipped.
