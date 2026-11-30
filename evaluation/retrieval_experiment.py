"""Fixed retrieval ablations; use development first, then frozen validation once."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import faiss
import numpy as np
from fastembed.rerank.cross_encoder import TextCrossEncoder

from evaluation.benchmark import distribution,manifest,rank_metrics
from scripts.hybrid_retrieval import HybridRetriever
from scripts.retrieval import QueryEmbedder,search

ROOT=Path(__file__).resolve().parents[1]


def run(args):
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=False)
    questions=Path(args.questions).resolve()
    dataset=json.loads(questions.read_text(encoding="utf-8"))
    chunks=json.loads((ROOT/"data/runtime_metadata.json").read_text(encoding="utf-8"))["chunks"]
    index=faiss.read_index(str(ROOT/"data/faiss_index.bin"))
    embedder=QueryEmbedder(cache_dir=str(ROOT/"tmp/model-cache"),local_files_only=True)
    reranker=TextCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2",threads=4,
                             cache_dir=str(ROOT/"tmp/reranker-cache"),local_files_only=True)
    retriever=HybridRetriever(index,chunks,reranker)
    embedder.encode("warmup")
    list(reranker.rerank("warmup",["Warm up the model."]))
    records=[]
    for i,q in enumerate(dataset["cases"]):
        vector=embedder.encode(q["question"])
        # Rotate the execution order to reduce systematic first/last bias.
        modes=["dense","hybrid","dense_rerank","hybrid_rerank"]
        modes=modes[i%4:]+modes[:i%4]
        for mode in modes:
            start=perf_counter()
            if mode=="dense":
                ids,scores,_=search(index,chunks,vector,q["subject"])
            else:
                ids,scores,_=retriever.retrieve(q["question"],vector,q["subject"],mode=mode)
            elapsed=(perf_counter()-start)*1000
            row=dict(id=q["id"],kind=q["kind"],strategy=mode,question=q["question"],
                     accepted=bool(ids),ranking_ms=elapsed,
                     retrieved=[dict(row=j,chapter_file=chunks[j]["chapter_file"],section=chunks[j]["section"],
                                     cosine=scores[n]) for n,j in enumerate(ids)])
            if q["kind"]=="in_domain":
                row.update(rank_metrics(ids,chunks,q["gold_sections"]))
                row["reference_section_hit_at_1"]=rank_metrics(ids[:1],chunks,q["gold_sections"])["reference_section_hit_at_5"]
            records.append(row)
        with (output/"per-query.jsonl").open("a",encoding="utf-8") as f:
            for row in records[-4:]:
                f.write(json.dumps(row,ensure_ascii=False)+"\n")
        if (i+1)%6==0:
            print(f"Evaluated {i+1}/{len(dataset['cases'])}",flush=True)
    summary={}
    for mode in ["dense","hybrid","dense_rerank","hybrid_rerank"]:
        rows=[r for r in records if r["strategy"]==mode and r["kind"]=="in_domain"]
        ood=[r for r in records if r["strategy"]==mode and r["kind"]=="out_of_domain"]
        summary[mode]=dict(n=len(rows),hits_at_1=sum(r['reference_section_hit_at_1'] for r in rows),
            hits_at_5=sum(r['reference_section_hit_at_5'] for r in rows),
            mrr_at_5=sum(r['reference_section_mrr_at_5'] for r in rows)/len(rows),
            ood_rejected=sum(not r['accepted'] for r in ood),ood_n=len(ood),
            ranking_ms=distribution([r['ranking_ms'] for r in rows]))
    report=dict(summary=summary,provenance=dataset['provenance'],
        config=dict(dense_candidates=30,lexical_candidates=30,rrf_constant=60,rerank_candidates=20,
                    output_k=5,threshold=0.35,reranker="Xenova/ms-marco-MiniLM-L-6-v2",reranker_threads=4,
                    timings_exclude_embedding=True),
        manifest=manifest([ROOT/p for p in ['scripts/hybrid_retrieval.py','scripts/retrieval.py',
             'data/runtime_metadata.json','data/faiss_index.bin','evaluation/retrieval_experiment.py']]+[questions]))
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--questions',default='evaluation/questions.json')
    p.add_argument('--output',required=True)
    run(p.parse_args())
