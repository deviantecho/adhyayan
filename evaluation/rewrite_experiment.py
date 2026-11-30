"""Compare raw follow-ups, history concatenation and the actual app rewrite prompt."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import faiss

from evaluation.benchmark import distribution,manifest,rank_metrics
from evaluation.model_client import measured_client
from scripts.query_rewriting import rewrite_prompt
from scripts.retrieval import QueryEmbedder,search

ROOT=Path(__file__).resolve().parents[1]


def run(args):
    output=Path(args.output);output.mkdir(parents=True,exist_ok=False)
    dataset=json.loads((ROOT/'evaluation/conversations.json').read_text(encoding='utf-8'))
    chunks=json.loads((ROOT/'data/runtime_metadata.json').read_text(encoding='utf-8'))['chunks']
    index=faiss.read_index(str(ROOT/'data/faiss_index.bin'))
    embedder=QueryEmbedder(cache_dir=str(ROOT/'tmp/model-cache'),local_files_only=True)
    embedder.encode('warmup')
    client=None if args.offline else measured_client(output,provider=args.provider,model=args.model,max_calls=len(dataset['cases']))
    records=[]
    for case in dataset['cases']:
        modes=['raw','history_concat']+([] if args.offline else ['llm_rewrite'])
        for mode in modes:
            start=perf_counter();query=case['question'];error=None
            if mode=='history_concat':
                query='\n'.join(m['content'] for m in case['history'][-6:])+'\n'+query
            elif mode=='llm_rewrite':
                client.phase='query_rewrite';client.case_id=case['id']
                try:
                    query=client.complete(rewrite_prompt(query,case['history']),max_output_tokens=192).strip()
                    if not query: raise ValueError('Empty rewritten query')
                except Exception as exc:
                    error=type(exc).__name__;query=case['question']
            rewrite_ms=(perf_counter()-start)*1000
            vector=embedder.encode(query)
            ids,scores,_=search(index,chunks,vector,case['subject'])
            row=dict(id=case['id'],strategy=mode,question=case['question'],history=case['history'],
                     retrieval_query=query,status='fallback' if error else 'ok',error_type=error,
                     rewrite_ms=rewrite_ms,total_retrieval_ms=(perf_counter()-start)*1000,
                     retrieved=[dict(row=i,section=chunks[i]['section'],score=scores[n]) for n,i in enumerate(ids)],
                     **rank_metrics(ids,chunks,case['gold_sections']))
            records.append(row)
            with (output/'per-query.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
        print(f"Completed {case['id']}",flush=True)
    strategies={}
    for strategy in sorted({r['strategy'] for r in records}):
        rows=[r for r in records if r['strategy']==strategy]
        strategies[strategy]=dict(n=len(rows),hits_at_5=sum(r['reference_section_hit_at_5'] for r in rows),
            mrr_at_5=sum(r['reference_section_mrr_at_5'] for r in rows)/len(rows),
            fallback_count=sum(r['status']=='fallback' for r in rows),
            rewrite_ms=distribution([r['rewrite_ms'] for r in rows]),
            total_retrieval_ms=distribution([r['total_retrieval_ms'] for r in rows]))
    report=dict(schema_version=1,experiment='query_rewriting',strategies=strategies,
        provenance=dataset['provenance'],usage=client.summary() if client else None,
        manifest=manifest([ROOT/p for p in ['evaluation/conversations.json','evaluation/rewrite_experiment.py',
            'evaluation/model_client.py','evaluation/pricing.json','scripts/query_rewriting.py','scripts/retrieval.py',
            'data/runtime_metadata.json','data/faiss_index.bin']]))
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(strategies,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True)
    p.add_argument('--offline',action='store_true',help='Run non-LLM baselines only')
    p.add_argument('--provider',choices=['gemini','omniroute','openai-compatible'],help='Defaults to LLM_PROVIDER')
    p.add_argument('--model',help='Defaults to the configured provider model')
    run(p.parse_args())
