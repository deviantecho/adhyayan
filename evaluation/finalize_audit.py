"""Complete an audit with explicit refusal controls and targeted format repair.

Creates new reports with full lineage; never overwrites the source measurements.
"""
import argparse
import copy
import json
from pathlib import Path

from evaluation.complete_experiments import (ROOT,SOURCES,Context,Checkpoint,RequestBudget,
    StopCampaign,read,write,publish)
from evaluation.benchmark import digest,manifest
from evaluation.evidence_spans import catalog,SpanGrades,resolve_grades,EVIDENCE_RULES
from evaluation.model_client import measured_client

REFUSAL = 'I could not find this information in the NCERT data.'


def refusal_control(record):
    if (record.get('status') != 'retrieval_refusal' or record.get('answer') != REFUSAL
            or record.get('passages') != [] or record.get('sources') != []):
        raise ValueError('Not an exact production empty-context refusal')
    return dict(is_refusal=True, answerable_from_context=False, claims=[],
                overall_reason='Deterministic check of the recorded empty-context production refusal. No factual claims and no model faithfulness score.')


def run(args):
    context=Context();budget=RequestBudget(args.max_calls);progress=[]
    for kind in ['graded','faithfulness']:
        source=Path(str(args.source_prefix)+'-ultra-'+kind).resolve()
        original=read(source/'checkpoint.json');source_config=original['config']
        # Verify the measurement lineage before importing any result.
        for name,expected in original['manifest']['source_sha256'].items():
            if digest(ROOT/name)!=expected:raise ValueError('Source measurement inputs changed')
        source_files=[source/name for name in ['checkpoint.json','report.json','calls.jsonl']]
        config=dict(source_config, completion_protocol='short-excerpt-alias-repair-and-refusal-controls-v2',
                    inherited_run=source.relative_to(ROOT).as_posix(),
                    inherited_sha256={p.name:digest(p) for p in source_files})
        out=Path(str(args.output_prefix)+'-ultra-'+kind)
        checkpoint=Checkpoint(out,config,manifest(SOURCES+[Path(__file__).resolve()]+source_files))
        client=measured_client(out,provider='openai-compatible',model=config['model'],max_calls=args.max_calls)
        if client.endpoint!=config['endpoint'] or client.request_options!=config['request_options']:
            raise ValueError('Provider settings changed since source run')
        if not checkpoint.state.get('imported'):
            checkpoint.state['records']=copy.deepcopy(original['records'])
            checkpoint.state['events']=copy.deepcopy(original['events'])
            (out/'calls.jsonl').write_bytes((source/'calls.jsonl').read_bytes())
            checkpoint.state['imported']=True;checkpoint.save()
        state=checkpoint.state;state['blocked_reason']=None
        if kind=='graded':
            original_calls=[json.loads(line) for line in (source/'calls.jsonl').read_text(encoding='utf-8').splitlines()]
            for case in context.worksheet['cases']:
                record=state['records'][case['id']]
                if record['status']=='ok':continue
                documents={d['doc_id']:d['text'] for d in case['documents']}
                excerpts={f'E{i+1:03}':entry for i,entry in enumerate(catalog(documents).values())}
                grouped=[dict(doc_id=doc,excerpts=[dict(evidence_id=key,text=value['text'])
                    for key,value in excerpts.items() if value['document_id']==doc]) for doc in documents]
                prompt=EVIDENCE_RULES+'''
Grade every document once: 0 irrelevant; 1 related topic without useful answer evidence;
2 partially answers; 3 directly and substantially answers. Every positive grade requires
evidence_ids belonging to that document. Grade usefulness, not word overlap. No ranking
or retrieval strategy is provided. Give a concise rationale for each grade.
Use only the short E-prefixed evidence IDs grouped inside the document being graded.
'''+json.dumps(dict(question=case['question'],documents=grouped),ensure_ascii=False)
                client.case_id=case['id'];client.phase='relevance_targeted_format_repair'
                try:
                    raw=budget.call(client,prompt,schema=SpanGrades,max_output_tokens=config['judge_tokens'])
                    judgment,labels=resolve_grades(SpanGrades.model_validate_json(raw),documents,excerpts)
                    record.update(status='ok',judgment=judgment,labels=labels,excerpts=excerpts,
                                  completion_method='targeted_format_repair')
                    record.pop('error_type',None);checkpoint.event(case['id'],client.phase,'ok')
                except Exception as error:
                    record.update(status='error',error_type=type(error).__name__)
                    checkpoint.event(case['id'],client.phase,'error',error)
                    if isinstance(error,StopCampaign):state['blocked_reason']=str(error);break
        else:
            for record in state['records'].values():
                if record.get('judge_status')=='ok':
                    record.setdefault('judgment_method','llm');continue
                try:
                    judgment=refusal_control(record)
                except ValueError:
                    continue
                record.update(judgment=judgment,judge_status='ok',judgment_method='deterministic_refusal_control')
                record.pop('judge_error_type',None)
                checkpoint.event(record['id'],'exact_empty_context_refusal_control','ok')
        checkpoint.save();completion=publish(checkpoint,client,context)
        report=read(out/'report.json')
        report['inherited_api_calls']=len((source/'calls.jsonl').read_text(encoding='utf-8').splitlines())
        report['usage']['note']+=' Includes inherited calls from the explicitly linked source run; copied records are not new API measurements.'
        if kind=='faithfulness':
            rows=state['records'].values()
            report['summary']['llm_judged_cases']=sum(r.get('judge_status')=='ok' and r.get('judgment_method')=='llm' for r in rows)
            report['summary']['deterministic_refusal_controls']=sum(r.get('judgment_method')=='deterministic_refusal_control' for r in rows)
            report['summary']['note']='Claims are extracted and judged by an LLM. Exact empty-context production refusals are verified deterministically, excluded from claim support, and counted separately. No independent human review or baseline reduction claim.'
        else:
            report['scope']+=' Valid source-run labels are preserved; failed IDs receive explicitly logged targeted format correction without relaxing source validation.'
        write(out/'report.json',report)
        progress.append(dict(run=out.name,**completion))
        print(json.dumps(progress[-1]),flush=True)
    root=Path(args.output_prefix);root.mkdir(exist_ok=True,parents=True)
    write(root/'campaign.json',dict(runs=progress,new_api_calls=args.max_calls-budget.remaining))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-prefix',required=True)
    parser.add_argument('--output-prefix',required=True)
    parser.add_argument('--max-calls',type=int,default=1)
    args=parser.parse_args()
    if args.max_calls<1:parser.error('Use a positive call budget')
    run(args)
