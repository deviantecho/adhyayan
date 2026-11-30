"""Provider-independent retrieval shared by the app and evaluation harness."""
import os
import re
from time import perf_counter

import numpy as np
from fastembed import TextEmbedding

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


class QueryEmbedder:
    def __init__(self, model_name=MODEL_NAME, cache_dir=None, local_files_only=False):
        self._model = TextEmbedding(
            model_name=model_name,
            cache_dir=cache_dir or os.getenv("FASTEMBED_CACHE_PATH"),
            local_files_only=local_files_only,
        )

    def encode(self, text, normalize_embeddings=True):
        vector = np.asarray(next(iter(self._model.embed([text]))), dtype="float32")
        norm = np.linalg.norm(vector)
        return vector / norm if normalize_embeddings and norm > 0 else vector


def search(index, chunks, vector, subject="All Subjects", k=5, threshold=0.35,
           strategy="scoped"):
    """Return (metadata row indices, cosine scores, FAISS-only milliseconds).

    scoped: exact search, then select textbook chapters in the requested subject.
    legacy: reproduce the previous global top-15, threshold, subject-filter path.
    unfiltered: dense baseline without subject information (global top-5).
    The threshold gates the best eligible result; it is not a calibrated probability.
    """
    if strategy not in {"scoped", "legacy", "unfiltered"}:
        raise ValueError(f"Unknown retrieval strategy: {strategy}")
    if k < 1 or index.ntotal != len(chunks):
        raise ValueError("k must be positive and index/metadata counts must agree")
    count = index.ntotal if strategy == "scoped" else (15 if strategy == "legacy" else k)
    if not count:
        return [], [], 0.0
    start = perf_counter()
    scores, rows = index.search(np.asarray(vector, dtype="float32").reshape(1, -1),
                                min(count, index.ntotal))
    search_ms = (perf_counter() - start) * 1000
    pairs = [(int(row), float(score)) for row, score in zip(rows[0], scores[0]) if row >= 0]
    if strategy != "scoped" and pairs and pairs[0][1] < threshold:
        return [], [], search_ms
    if strategy != "unfiltered":
        pairs = [(row, score) for row, score in pairs
                 if subject == "All Subjects" or chunks[row]["subject"].lower() == subject.lower()]
    if strategy == "scoped":
        pairs = [(row, score) for row, score in pairs
                 if re.fullmatch(r"chapter\d+", chunks[row]["chapter_file"])]
        if pairs and pairs[0][1] < threshold:
            pairs = []
    pairs = pairs[:k]
    return [p[0] for p in pairs], [p[1] for p in pairs], search_ms
