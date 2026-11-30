"""Run real local retrieval measurements without an LLM or API key.

python -m evaluation.benchmark --output evaluation/runs/local --repeats 5
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
from time import perf_counter

import faiss
import numpy as np

from scripts.retrieval import QueryEmbedder, MODEL_NAME, search

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def section_key(chunk):
    return tuple(chunk[k] for k in ("subject", "chapter_file", "section"))


def rank_metrics(rows, chunks, gold):
    """Reference-section Hit@5 and reciprocal first relevant chunk rank.

    Unjudged sections are nonmatches, not assertions of irrelevance. We therefore
    intentionally do not report chunk precision, recall or answer accuracy.
    """
    relevant = {section_key(g) for g in gold}
    ranks = [rank for rank, row in enumerate(rows, 1) if section_key(chunks[row]) in relevant]
    return {"reference_section_hit_at_5": int(bool(ranks)),
            "reference_section_mrr_at_5": 1 / min(ranks) if ranks else 0.0}


def distribution(values):
    if not values:
        return {"n": 0, "p50": None, "p95": None, "max": None}
    return dict(n=len(values), p50=float(np.percentile(values, 50)),
                p95=float(np.percentile(values, 95)), max=float(max(values)))


def wilson(successes, total):
    if not total:
        return None
    z = 1.959963984540054
    p = successes / total
    center = (p + z*z/(2*total)) / (1+z*z/total)
    half = z * math.sqrt(p*(1-p)/total+z*z/(4*total*total)) / (1+z*z/total)
    return [center-half, center+half]


class BM25:
    """Fixed lexical baseline: k1=1.5, b=0.75, lowercase word tokens, no stemming."""
    def __init__(self, chunks):
        self.docs = [Counter(re.findall(r"\w+", c["text"].lower())) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lengths) / len(self.docs)
        df = Counter(t for d in self.docs for t in d)
        self.idf = {t: math.log(1+(len(self.docs)-n+0.5)/(n+0.5)) for t, n in df.items()}

    def search(self, question, chunks, subject, k=5):
        terms = set(re.findall(r"\w+", question.lower()))
        scores = []
        for i, (doc, length) in enumerate(zip(self.docs, self.lengths)):
            if chunks[i]["subject"].lower() != subject.lower():
                continue
            if not re.fullmatch(r"chapter\d+", chunks[i]["chapter_file"]):
                continue
            score = sum(self.idf.get(t, 0)*doc[t]*2.5 /
                        (doc[t]+1.5*(0.25+0.75*length/self.avg)) for t in terms)
            scores.append((score, i))
        return [i for score, i in sorted(scores, key=lambda p: (-p[0], p[1]))[:k] if score > 0]


def manifest(paths):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
    return dict(created_utc=datetime.now(timezone.utc).isoformat(),
                git_commit=git("rev-parse", "HEAD"), git_dirty=bool(git("status", "--porcelain")),
                source_sha256={str(p.relative_to(ROOT)).replace("\\", "/"): digest(p) for p in paths},
                python=platform.python_version(), os=platform.platform(), cpu=platform.processor(),
                logical_cpus=os.cpu_count(), packages={p: version(p) for p in
                ["numpy", "faiss-cpu", "fastembed", "onnxruntime", "tokenizers"]})


def corpus_audit(index, chunks):
    import pymupdf
    pdfs = []
    for path in sorted((ROOT / "data/pdfs").rglob("*.pdf")):
        with pymupdf.open(path) as doc:
            pdfs.append(dict(path=path.relative_to(ROOT).as_posix(), pages=len(doc), sha256=digest(path)))
    chapters = sorted({(c["subject"], c["chapter_file"]) for c in chunks
                       if re.fullmatch(r"chapter\d+", c["chapter_file"])})
    vectors = index.reconstruct_n(0, index.ntotal)
    stored = np.asarray([c["embedding"] for c in chunks], dtype="float32")
    return dict(index_vectors=index.ntotal, dimensions=index.d, index_type=type(index).__name__,
                index_bytes=(ROOT / "data/faiss_index.bin").stat().st_size,
                metadata_rows=len(chunks), subjects=dict(Counter(c["subject"] for c in chunks)),
                textbook_chapters=len(chapters), chapters=[list(c) for c in chapters],
                nonchapter_chunks=sum(not re.fullmatch(r"chapter\d+", c["chapter_file"]) for c in chunks),
                chunks_with_replacement_character=sum("\ufffd" in c["text"] for c in chunks),
                vector_metadata_max_absolute_error=float(np.max(np.abs(vectors-stored))),
                unit_norm_max_error=float(np.max(np.abs(np.linalg.norm(vectors, axis=1)-1))),
                pdf_files=len(pdfs), pdf_pages=sum(p["pages"] for p in pdfs), pdfs=pdfs)


def run(args):
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    question_path = Path(args.questions).resolve()
    dataset = json.loads(question_path.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    if len({q["id"] for q in cases}) != len(cases):
        raise ValueError("Question IDs must be unique")
    chunks = json.loads((ROOT / "data/chunk_metadata.json").read_text(encoding="utf-8"))
    index = faiss.read_index(str(ROOT / "data/faiss_index.bin"))
    if index.ntotal != len(chunks):
        raise ValueError("Index/metadata mismatch")
    sections = {section_key(c) for c in chunks}
    for q in cases:
        if q["kind"] == "in_domain" and (not q["gold_sections"] or
                any(section_key(g) not in sections for g in q["gold_sections"])):
            raise ValueError(f"Missing gold section for {q['id']}")
    audit = corpus_audit(index, chunks)
    if audit["vector_metadata_max_absolute_error"] > 1e-6 or audit["unit_norm_max_error"] > 1e-3:
        raise ValueError("Index is not aligned with normalized metadata embeddings")
    model_start = perf_counter()
    embedder = QueryEmbedder(cache_dir=args.cache_dir, local_files_only=not args.allow_download)
    load_ms = (perf_counter()-model_start)*1000
    first_start = perf_counter()
    embedder.encode("Warm up the query encoder.")
    first_ms = (perf_counter()-first_start)*1000
    bm25 = BM25(chunks)
    rows = []
    latency = []
    # Every repeat re-encodes the question. Do not time precomputed embeddings as retrieval.
    for repeat in range(args.repeats):
        order = np.random.default_rng(20261130+repeat).permutation(len(cases))
        for position in order:
            q = cases[int(position)]
            start = perf_counter()
            vector = embedder.encode(q["question"])
            embedding_ms = (perf_counter()-start)*1000
            t = perf_counter()
            found, scores, search_ms = search(index, chunks, vector, q["subject"])
            retrieval_ms = embedding_ms+(perf_counter()-t)*1000
            latency.append(dict(id=q["id"], repeat=repeat, embedding_ms=embedding_ms,
                                faiss_ms=search_ms, retrieval_ms=retrieval_ms))
            if repeat:
                continue
            for strategy in ("unfiltered", "legacy", "scoped", "bm25"):
                if strategy == "bm25":
                    if q["kind"] != "in_domain":
                        continue  # lexical scores have no calibrated rejection threshold
                    ids = bm25.search(q["question"], chunks, q["subject"])
                    values = []
                elif strategy == "scoped":
                    ids, values = found, scores
                else:
                    ids, values, _ = search(index, chunks, vector, q["subject"], strategy=strategy)
                row = dict(id=q["id"], kind=q["kind"], strategy=strategy,
                           question=q["question"], subject=q["subject"], accepted=bool(ids),
                           difficulty=q.get("difficulty"), gold_sections=q["gold_sections"],
                           retrieved=[dict(row=i, subject=chunks[i]["subject"],
                           chapter_file=chunks[i]["chapter_file"], section=chunks[i]["section"],
                           chunk_id=chunks[i]["chunk_id"], score=values[n] if values else None)
                           for n, i in enumerate(ids)])
                if q["kind"] == "in_domain":
                    row.update(rank_metrics(ids, chunks, q["gold_sections"]))
                rows.append(row)
        print(f"Completed repeat {repeat+1}/{args.repeats}: {len(cases)} queries", flush=True)
    aggregates = {}
    for strategy in ("unfiltered", "legacy", "scoped", "bm25"):
        judged = [r for r in rows if r["strategy"] == strategy and r["kind"] == "in_domain"]
        out = [r for r in rows if r["strategy"] == strategy and r["kind"] == "out_of_domain"]
        hits = sum(r["reference_section_hit_at_5"] for r in judged)
        aggregates[strategy] = dict(n=len(judged), hits=hits, hit_at_5=hits/len(judged),
            mrr_at_5=sum(r["reference_section_mrr_at_5"] for r in judged)/len(judged),
            hit_wilson_95=wilson(hits, len(judged)),
            in_domain_rejected=sum(not r["accepted"] for r in judged),
            out_of_domain_n=len(out), out_of_domain_rejected=sum(not r["accepted"] for r in out),
            by_subject={s: dict(n=sum(r["subject"]==s for r in judged),
                hits=sum(r["reference_section_hit_at_5"] for r in judged if r["subject"]==s))
                for s in sorted({r["subject"] for r in judged})})
    sources = [ROOT / p for p in ["data/faiss_index.bin", "data/chunk_metadata.json",
               "scripts/retrieval.py", "scripts/rag_engine.py", "evaluation/benchmark.py"]]
    if question_path.is_relative_to(ROOT):
        sources.append(question_path)
    report = dict(manifest=manifest(sources), dataset_provenance=dataset["provenance"],
                  questions_sha256=digest(question_path), model=MODEL_NAME,
                  model_files_sha256={p.relative_to(Path(args.cache_dir)).as_posix(): digest(p)
                      for p in Path(args.cache_dir).rglob("*") if p.is_file() and
                      p.suffix in {".onnx", ".json", ".txt"}},
                  config=dict(k=5, threshold=0.35, repeats=args.repeats, concurrency=1,
                              warmed=True, quality_queries_not_multiplied_by_repeats=True),
                  corpus=audit, quality=aggregates, startup=dict(model_load_ms=load_ms, first_encode_ms=first_ms),
                  latency_ms={key: distribution([r[key] for r in latency]) for key in
                              ["embedding_ms", "faiss_ms", "retrieval_ms"]})
    for name, value in [("report.json", report), ("per-query.json", rows), ("latency-samples.json", latency)]:
        (output / name).write_text(json.dumps(value, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    lines = ["# Local retrieval diagnostic", "", f"Dataset: {dataset['provenance']}", "",
             "Reference-section matches are not answer accuracy or exhaustive relevance judgments.", "",
             "| Strategy | Reference-section Hit@5 | MRR@5 | OOD rejected |",
             "| --- | --- | --- | --- |"]
    for strategy, values in aggregates.items():
        lines.append(f"| {strategy} | {values['hits']}/{values['n']} ({values['hit_at_5']:.1%}) | "
                     f"{values['mrr_at_5']:.3f} | {values['out_of_domain_rejected']}/{values['out_of_domain_n']} |")
    lines += ["", "Single-client warm local timings; excludes LLM, HTTP and UI.", "",
              "| Stage | Samples | p50 ms | p95 ms | Max ms |", "| --- | --- | --- | --- | --- |"]
    for name, values in report["latency_ms"].items():
        lines.append(f"| {name} | {values['n']} | {values['p50']:.3f} | {values['p95']:.3f} | {values['max']:.3f} |")
    lines += ["", "Raw results, environment, code/model/corpus hashes and startup times are in report.json.",
              "No LLM calls were made. OOD rejection is a retrieval-gate result, not a hallucination measurement."]
    (output / "summary.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", default=str(ROOT / "evaluation/questions.json"))
    parser.add_argument("--output", required=True)
    parser.add_argument("--cache-dir", default=str(ROOT / "tmp/model-cache"))
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be >= 1")
    run(args)
