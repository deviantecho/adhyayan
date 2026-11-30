"""Graded qrels metrics with explicit judgment coverage; no invented labels."""
import argparse
import json
import math
from pathlib import Path


def retrieval_metrics(ranking, judgments, k):
    if k < 1 or len(ranking) != len(set(ranking)):
        raise ValueError("k must be positive and ranked document IDs unique")
    if any(type(g) is not int or g not in {0, 1, 2, 3} for g in judgments.values()):
        raise ValueError("Relevance grades must be integers 0-3")
    relevant = {doc for doc, grade in judgments.items() if grade > 0}
    top = ranking[:k]
    hits = len(set(top) & relevant)
    first = next((i for i, doc in enumerate(top, 1) if doc in relevant), None)
    dcg = sum((2**judgments.get(doc, 0)-1)/math.log2(i+1) for i, doc in enumerate(top, 1))
    ideal = sum((2**grade-1)/math.log2(i+1) for i, grade in enumerate(sorted(judgments.values(), reverse=True)[:k], 1))
    return dict(k=k, hit=int(hits>0), recall=hits/len(relevant) if relevant else None,
                reciprocal_rank=1/first if first else 0.0,
                ndcg=dcg/ideal if ideal else None,
                judged_fraction=sum(doc in judgments for doc in top)/len(top) if top else None,
                relevant_judged=len(relevant), retrieved=len(top))


def score_run(qrels, run, k=5):
    if qrels['corpus_sha256'] != run['corpus_sha256']:
        raise ValueError("Rankings and judgments refer to different corpora")
    allowed={'human':'reviewed','llm':'machine_labeled'}
    if not qrels.get('assessor') or allowed.get(qrels.get('assessor_type')) != qrels.get('status'):
        raise ValueError("Scoring requires an identified assessor and explicit human-reviewed or machine-labeled status")
    if qrels.get('scope') not in {'pooled', 'exhaustive'}:
        raise ValueError("Declare pooled or exhaustive relevance judgment scope")
    judgments = qrels['queries']
    if set(judgments) != set(run['queries']):
        raise ValueError("Rankings and qrels must contain exactly the same query IDs")
    rows = {qid: retrieval_metrics(ranking, judgments[qid], k) for qid, ranking in run['queries'].items()}
    averages = {}
    for metric in ['recall', 'reciprocal_rank', 'ndcg', 'judged_fraction']:
        values = [r[metric] for r in rows.values() if r[metric] is not None]
        averages[metric] = dict(value=sum(values)/len(values) if values else None, denominator=len(values))
    return dict(schema_version=1, experiment='graded_retrieval', k=k, n=len(rows), scope=qrels['scope'],
                assessor=qrels['assessor'], assessor_type=qrels['assessor_type'], averages=averages, per_query=rows,
                note="Unjudged documents have zero gain; pooled recall is recall over known relevant judgments, not all relevant corpus documents.")


def worksheet_to_qrels(worksheet):
    if worksheet.get('assessor_type')!='human' or worksheet.get('status')!='reviewed' or not worksheet.get('assessor','').strip():
        raise ValueError('Identify the human assessor and explicitly mark the worksheet reviewed')
    queries={}
    for case in worksheet['cases']:
        if case['id'] in queries:raise ValueError('Duplicate query ID')
        labels={}
        for document in case['documents']:
            if document['doc_id'] in labels:raise ValueError('Duplicate document ID')
            if not document.get('rationale','').strip():raise ValueError('Every human judgment needs a rationale')
            grade=document.get('grade')
            if type(grade) is not int or grade not in {0,1,2,3}:raise ValueError('All grades must be completed')
            labels[document['doc_id']]=grade
        queries[case['id']]=labels
    return {**{k:worksheet[k] for k in ['corpus_sha256','scope','assessor','assessor_type','status']},'queries':queries}


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    inputs=p.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--qrels')
    inputs.add_argument('--worksheet',help='Completed human worksheet exported by pooled_judgments')
    p.add_argument('--run',required=True)
    p.add_argument('--k',type=int,default=5)
    p.add_argument('--output',required=True)
    args=p.parse_args()
    qrels=worksheet_to_qrels(json.loads(Path(args.worksheet).read_text(encoding='utf-8'))) if args.worksheet else json.loads(Path(args.qrels).read_text(encoding='utf-8'))
    report=score_run(qrels,
                     json.loads(Path(args.run).read_text(encoding='utf-8')),args.k)
    target=Path(args.output)
    if target.exists():
        p.error('Use a new output file')
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
