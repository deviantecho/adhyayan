"""Build an offline, self-contained dashboard from recorded evaluation artifacts."""
import argparse
from datetime import datetime,timezone
import json
import base64
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def collect(results):
    runs=[]
    for path in sorted(Path(results).glob('*/report.json')):
        r=json.loads(path.read_text(encoding='utf-8'));kind=r.get('experiment')
        charts=[];facts=[];kpis=[];status='Recorded'
        if kind=='query_rewriting':
            kind='Query rewriting';scope=r['provenance']
            fallbacks=sum(v['fallback_count'] for v in r['strategies'].values())
            if fallbacks:
                status='Incomplete · rewrite fallbacks'
                scope+=' Failed rewrites use the raw query. Their retrieval scores describe fallback behavior, not successful model rewriting.'
            charts=[dict(label=s,value=v['hits_at_5']/v['n'],detail=f"{v['hits_at_5']}/{v['n']} reference-section Hit@5; MRR {v['mrr_at_5']:.3f}; {v['fallback_count']} fallbacks") for s,v in r['strategies'].items()]
            for chart in charts:chart['metric']='Hit@5'
            charts += [dict(label=s,value=v['mrr_at_5'],metric='MRR@5',detail=f"{v['n']} development conversations") for s,v in r['strategies'].items()]
            for chart in charts:
                if r['strategies'][chart['label']]['fallback_count']:
                    chart['label']+=' (includes fallbacks)'
            kpis=[dict(label='Conversations',value=str(max(v['n'] for v in r['strategies'].values())),detail='Frozen development set'),dict(label='Strategies',value=str(len(r['strategies'])),detail='Same questions and corpus'),dict(label='Rewrite fallbacks',value=str(sum(v['fallback_count'] for v in r['strategies'].values())),detail='Included in retrieval scores')]
            facts=[dict(label=s+' retrieval p95',value=f"{v['total_retrieval_ms']['p95']:.1f} ms") for s,v in r['strategies'].items()]
        elif kind=='graded_retrieval':
            kind='Graded retrieval';scope=r['scope'];status=r['status']
            if r.get('strategies'):
                for s,v in r['strategies'].items():
                    for metric in ['recall','reciprocal_rank','ndcg']:
                        a=v['averages'][metric]
                        if a['value'] is not None:charts.append(dict(label=s,metric={'recall':'Recall@5','reciprocal_rank':'MRR@5','ndcg':'NDCG@5'}[metric],value=a['value'],detail=f"{a['denominator']} questions; pooled LLM judgments"))
            facts=[dict(label='Labeled questions',value=f"{r['labeled_queries']}/{r['attempted_queries']}"),dict(label='Pooled documents',value=str(r['pooled_documents']))]
            kpis=[dict(label='Valid judgments',value=f"{r['labeled_queries']}/{r['attempted_queries']}",detail='Complete query-level labels'),dict(label='Pooled passages',value=str(r['pooled_documents']),detail='Dense + BM25 result union'),dict(label='Label source',value='LLM',detail='Human validation pending')]
        elif kind=='faithfulness':
            kind='Faithfulness';scope=r['summary']['note'];s=r['summary']
            status='Needs human review'
            if s['supported_claim_fraction'] is not None:charts=[dict(label='Supported claims within the valid judged subset',value=s['supported_claim_fraction'],detail=f"{s['supported_claims']}/{s['claims']} extracted claims; only {s['judged']}/{s['attempts']} attempts judged successfully. Not overall answer accuracy.")]
            facts=[dict(label='Judged attempts',value=f"{s['judged']}/{s['attempts']}"),dict(label='Judged refusals',value=str(s['judged_refusals'])),dict(label='Generation / judge errors',value=f"{s['generation_errors']} / {s['judge_errors']}")]
            kpis=[dict(label='Valid judgments',value=f"{s['judged']}/{s['attempts']}",detail='Generation + evidence validation'),dict(label='Claims evaluated',value=str(s['claims']),detail='Within successfully judged answers'),dict(label='Failed cases',value=str(s['generation_errors']+s['judge_errors']),detail='Generation or judge errors')]
            status='Complete · LLM judged' if s['judged']==s['attempts'] else 'Incomplete · LLM judged'
            if 'deterministic_refusal_controls' in s:
                facts += [dict(label='LLM-judged cases',value=str(s['llm_judged_cases'])),dict(label='Deterministic refusal checks',value=str(s['deterministic_refusal_controls']))]
                for chart in charts:chart['detail']=f"{s['supported_claims']}/{s['claims']} LLM-extracted claims; {s['llm_judged_cases']} LLM-judged cases and {s['deterministic_refusal_controls']} separate refusal controls. Not answer accuracy."
            if 'excluded_refusal_claims' in s:
                facts += [dict(label='Refusal claims excluded from score',value=str(s['excluded_refusal_claims'])),dict(label='All extracted claims retained',value=str(s['all_extracted_claims']))]
            for chart in charts:chart['metric']='Claim support'
        elif 'http' in r and 'metadata' in r:
            kind='Backend performance';scope=r['metadata']['notes']+' HTTP uses a simulated 400 ms provider; localhost, 8 concurrent chats.'
            for x in sorted(r['http'],key=lambda x:(x['stream'],x['strategy'])):
                label=('Original' if x['strategy']=='baseline' else 'Optimized')+(' · streaming' if x['stream'] else ' · nonstreaming')
                detail=f"{x['chat_requests']} chats; {x['errors']} errors; simulated 400 ms provider"
                charts.append(dict(label=label,metric='Throughput (req/s)',value=x['effective_chat_rps'],detail=detail))
                charts.append(dict(label=label,metric='Health p95 (ms)',value=x['health_ms']['p95'],detail=detail))
            facts=[dict(label=f"{x['strategy']} {'stream' if x['stream'] else 'nonstream'} health p95",value=f"{x['health_ms']['p95']:.2f} ms") for x in r['http']]
            facts += [dict(label=f'{s} metadata payload',value=f'{n/1e6:.2f} MB') for s,n in r['metadata']['file_bytes'].items()]
            kpis=[dict(label='Concurrent chats',value='8',detail='Controlled local fixture'),dict(label='Provider delay',value='400 ms',detail='Simulated, not a live LLM'),dict(label='HTTP comparisons',value=str(len(r['http'])),detail='Original and optimized routes')]
        elif 'quality' in r:
            kind='Retrieval';scope=r['dataset_provenance']
            charts=[dict(label=s,value=v['hit_at_5'],detail=f"{v['hits']}/{v['n']} reference-section Hit@5; MRR {v['mrr_at_5']:.3f}") for s,v in r['quality'].items()]
            facts=[dict(label=k+' p95',value=f"{v['p95']:.2f} ms") for k,v in r['latency_ms'].items()]
            for chart in charts:chart['metric']='Hit@5'
            charts += [dict(label=s,value=v['mrr_at_5'],metric='MRR@5',detail=f"{v['n']} development questions") for s,v in r['quality'].items()]
            kpis=[dict(label='Quality questions',value=str(max(v['n'] for v in r['quality'].values())),detail='In-domain development set'),dict(label='Retrieval strategies',value=str(len(r['quality'])),detail='Fixed configurations'),dict(label='Timing observations',value=str(r['latency_ms']['retrieval_ms']['n']),detail='Repeats do not add quality samples')]
        elif 'summary' in r and 'dense' in r['summary']:
            kind='Retrieval';scope=r['provenance']+' Experimental alternatives were not promoted.'
            charts=[dict(label=s,value=v['hits_at_5']/v['n'],detail=f"{v['hits_at_5']}/{v['n']} reference-section Hit@5; MRR {v['mrr_at_5']:.3f}") for s,v in r['summary'].items()]
            for chart in charts:chart['metric']='Hit@5'
            charts += [dict(label=s,value=v['mrr_at_5'],metric='MRR@5',detail=f"{v['n']} development questions") for s,v in r['summary'].items()]
            kpis=[dict(label='Quality questions',value=str(max(v['n'] for v in r['summary'].values())),detail='Frozen development diagnostic'),dict(label='Retrieval strategies',value=str(len(r['summary'])),detail='Dense, hybrid and reranked'),dict(label='Production choice',value='Dense',detail='Alternatives did not pass the gate')]
        else:continue
        detail=[]
        for filename in ['per-query.jsonl','per-query.json','judgments.json']:
            source=path.parent/filename
            if source.exists():
                if source.suffix=='.jsonl':detail=[json.loads(line) for line in source.read_text(encoding='utf-8').splitlines() if line.strip()]
                else:detail=json.loads(source.read_text(encoding='utf-8'))
                break
        worksheet=path.parent/'worksheet.json'
        if worksheet.exists():
            questions={q['id']:q['question'] for q in json.loads(worksheet.read_text(encoding='utf-8'))['cases']}
            detail=[dict(row,question=questions.get(row.get('id'),row.get('question',''))) for row in detail]
        completion=r.get('completion')
        if completion:
            status='Complete · fixed set' if completion['status']=='complete' else 'Incomplete · '+completion['status']
            facts.insert(0,dict(label='Completed / planned cases',value=f"{completion['completed']}/{completion['planned']}"))
            kpis[0]=dict(label='Completed cases',value=f"{completion['completed']}/{completion['planned']}",detail=f"{completion['attempted']} cases attempted; checkpoints saved")
            scope+=' Completion requires every planned case to pass validation. '+(completion.get('blocked_reason') or '')
        usage=r.get('usage')
        if usage:
            facts += [dict(label='Reported input / output tokens',value=f"{usage['prompt_tokens']:,} / {usage['output_tokens']:,}"),
                      dict(label='Priced calls',value=f"{usage['priced_calls']}/{usage['attempts']}"),
                      dict(label='Known standard-rate estimate',value=f"${usage['known_estimated_cost_usd']:.6f}" if usage.get('known_estimated_cost_usd') is not None else 'Unknown'),
                      dict(label='Reported models',value=', '.join(usage['reported_models']))]
            scope+=' '+usage['note']
            scope+=' Experiment wall timings can include deliberate request pacing; calls.jsonl latency_ms excludes that pacing. Free-route latency includes routing and network effects.'
            if usage.get('provider_reported_cost_calls'):
                facts += [dict(label='Provider-reported cost coverage',value=f"{usage['provider_reported_cost_calls']}/{usage['attempts']} calls"),
                          dict(label='Provider-reported cost subtotal',value=f"${usage['known_provider_reported_cost_usd']:.6f}"),
                          dict(label='Provider-reported total',value=f"${usage['provider_reported_cost_usd']:.6f}" if usage.get('provider_reported_cost_usd') is not None else 'Unknown')]
                scope+=' Provider-reported cost is API metadata, not an independently reconciled invoice.'
        if not kpis:kpis=[dict(label='Evidence',value='Recorded',detail='See source report')]
        runs.append(dict(id=path.parent.name,kind=kind,status=status,scope=scope,charts=charts,facts=facts,kpis=kpis,
                         provider=(usage or {}).get('provider','gemini' if usage else 'local CPU'),
                         path=path.relative_to(ROOT).as_posix(),report=r,details=detail))
    register=ROOT/'evaluation/completion-status.json'
    current_paths={entry['report'] for entry in json.loads(register.read_text())['runs']} if register.exists() else set()
    for run in runs:
        run['current']=run['path'] in current_paths
        run['historical']=bool(current_paths) and run['kind'] in {'Query rewriting','Graded retrieval','Faithfulness'} and not run['current']
        if run['current'] and run['kind']=='Query rewriting':
            rewrite=run['report']['strategies'].get('llm_rewrite',{})
            if rewrite.get('n')==12 and rewrite.get('fallback_count')==0:
                run['status']='Complete · fixed set'
        if run['historical']:
            run['scope']='Historical trial retained for audit. Current completed runs are labeled in the run selector. '+run['scope']
    return dict(generated_utc=datetime.now(timezone.utc).isoformat(),runs=runs)


def build(results,output):
    data=collect(results)
    serialized=json.dumps(data,ensure_ascii=False).replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e')
    template=(ROOT/'evaluation/dashboard_template.html').read_text(encoding='utf-8')
    html=template.replace('__EVALUATION_DATA__',serialized)
    for name in ['geist','geist-mono']:
        path=ROOT/f'evaluation/assets/{name}-latin.woff2'
        html=html.replace('__'+name.upper().replace('-','_')+'_FONT__',base64.b64encode(path.read_bytes()).decode() if path.exists() else '')
    target=Path(output);target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(html,encoding='utf-8',newline='\n')
    print(f"Built {len(data['runs'])} runs into {target}")
    return data


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--results',default=str(ROOT/'evaluation/results'))
    p.add_argument('--output',default=str(ROOT/'evaluation/dashboard/index.html'))
    a=p.parse_args();build(a.results,a.output)
