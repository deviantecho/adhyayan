# Frozen comparison source

These files were copied from the working tree at the start of the optimization
task, after the first resume audit and before the performance edits. They are
not fabricated slow implementations. `api_main.py` retains the original async
handler that called blocking provider/retrieval code directly. `rag_engine.py`
retains the original full embedding-bearing JSON metadata load.

`manifest.json` records byte hashes. The saved first-audit report's
`scripts/rag_engine.py` and `scripts/retrieval.py` hashes can be checked against
these snapshots now that the working application has changed. No prior
benchmark result was overwritten.

Do not deploy this directory. `evaluation.load_fixture` imports the frozen
API only in an isolated local benchmark process, with the same deterministic
fake engine used for the current API.
