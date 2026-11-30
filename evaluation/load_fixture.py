"""Local-only load fixture: real API routes, deterministic blocking fake RAG.

Never deploy this module. It imports a frozen baseline or the working API and
substitutes only the expensive engine. No model calls or credentials are used.
"""
import importlib.util
import os
from pathlib import Path
import sys
import time
import types

DELAY = float(os.environ.get("BENCHMARK_PROVIDER_DELAY", "0.4"))


def answer(question, history, subject):
    time.sleep(DELAY)
    return "Controlled provider response.", ["Synthetic source"], [], history


def stream(question, history, subject):
    time.sleep(DELAY/2)
    yield {"type": "metadata", "sources": ["Synthetic source"], "retrieval_details": []}
    for _ in range(5):
        time.sleep(DELAY/10)
        yield {"type": "content", "content": "text "}
    yield {"type": "done", "updated_history": history, "answer": {"explanation": "text "*5}}


fake = types.ModuleType("scripts.rag_engine")
fake.ask_question = answer
fake.ask_question_stream = stream
fake.llm_provider = object()
fake.index = types.SimpleNamespace(ntotal=785)
fake.chunks = [dict(subject="science")]
sys.modules["scripts.rag_engine"] = fake
path = Path(os.environ["BENCHMARK_API_SOURCE"]).resolve()
spec = importlib.util.spec_from_file_location("benchmarked_api", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
app = module.app
