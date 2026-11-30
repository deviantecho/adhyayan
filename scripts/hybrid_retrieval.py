"""Optional dense/lexical fusion and cross-encoder reranking experiments.

Returned distances remain cosine similarities, never reranker logits. This
module is not enabled in production unless its validation warrants the cost.
"""
from collections import Counter
import math
import re
from time import perf_counter

import numpy as np

from .retrieval import search


class HybridRetriever:
    def __init__(self, index, chunks, reranker=None):
        self.index, self.chunks, self.reranker = index, chunks, reranker
        self.docs = [Counter(re.findall(r"\w+", c["text"].lower())) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.average_length = sum(self.lengths)/len(self.docs)
        df = Counter(term for doc in self.docs for term in doc)
        self.idf = {t:math.log(1+(len(chunks)-n+0.5)/(n+0.5)) for t,n in df.items()}

    def lexical(self, question, subject, k=30):
        terms = set(re.findall(r"\w+", question.lower()))
        scores = []
        for row, doc in enumerate(self.docs):
            chunk = self.chunks[row]
            if not re.fullmatch(r"chapter\d+",chunk["chapter_file"]):
                continue
            if subject != "All Subjects" and chunk["subject"].lower()!=subject.lower():
                continue
            score = sum(self.idf.get(t,0)*doc[t]*2.5 /
                        (doc[t]+1.5*(0.25+0.75*self.lengths[row]/self.average_length)) for t in terms)
            if score>0:
                scores.append((row,score))
        return [row for row,_ in sorted(scores,key=lambda p:(-p[1],p[0]))[:k]]

    def retrieve(self, question, vector, subject, mode="hybrid", k=5):
        if mode not in {"dense_rerank", "hybrid", "hybrid_rerank"}:
            raise ValueError(f"Unknown mode: {mode}")
        start = perf_counter()
        dense, cosines, faiss_ms = search(self.index,self.chunks,vector,subject,k=30)
        if not dense:
            return [], [], dict(faiss_ms=faiss_ms, ranking_ms=(perf_counter()-start)*1000)
        if mode.startswith("hybrid"):
            lexical = self.lexical(question,subject)
            fusion = Counter()
            for ranking in [dense,lexical]:
                for rank,row in enumerate(ranking,1):
                    fusion[row] += 1/(60+rank)
            candidates = sorted(fusion,key=lambda row:(-fusion[row],row))[:20]
        else:
            candidates = dense[:20]
        if mode.endswith("rerank"):
            if self.reranker is None:
                raise ValueError("Reranking requires a configured cross-encoder")
            logits = list(self.reranker.rerank(question,[self.chunks[row]["text"] for row in candidates],batch_size=8))
            if len(logits)!=len(candidates) or not np.isfinite(logits).all():
                raise ValueError("Reranker returned invalid scores")
            candidates = [row for row,_ in sorted(zip(candidates,logits),key=lambda p:(-p[1],p[0]))]
        rows = candidates[:k]
        vector=np.asarray(vector,dtype="float32").reshape(-1)
        distances=[float(np.dot(self.index.reconstruct(row),vector)) for row in rows]
        return rows, distances, dict(faiss_ms=faiss_ms,ranking_ms=(perf_counter()-start)*1000)
