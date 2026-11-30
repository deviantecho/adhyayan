"""Recompute a completed audit without counting refusal claims as answer quality."""
import argparse
import json
from pathlib import Path
import shutil

from evaluation.benchmark import manifest
from evaluation.faithfulness import summarize, Verdict, validate_verdict

ROOT=Path(__file__).resolve().parents[1]


def substantive_summary(records):
    result=summarize(records)
    valid=[r for r in records if r.get('judge_status')=='ok']
    claims=[c for r in valid if not r['judgment']['is_refusal'] for c in r['judgment']['claims']]
    excluded=sum(len(r['judgment']['claims']) for r in valid if r['judgment']['is_refusal'])
    supported=sum(c['verdict']=='supported' for c in claims)
    result.update(all_extracted_claims=len(claims)+excluded, excluded_refusal_claims=excluded,
                  claims=len(claims), supported_claims=supported,
                  supported_claim_fraction=supported/len(claims) if claims else None,
                  llm_judged_cases=sum(r.get('judgment_method')=='llm' for r in valid),
                  deterministic_refusal_controls=sum(r.get('judgment_method')=='deterministic_refusal_control' for r in valid),
                  note='Primary claim support includes only substantive answers. All refusal responses and their extracted claims are excluded from this score and retained separately. Same-model LLM judgments, not human-verified accuracy or a baseline reduction.')
    return result


def run(source,output):
    source=Path(source).resolve();output=Path(output).resolve()
    report=json.loads((source/'report.json').read_text())
    records=json.loads((source/'per-query.json').read_text(encoding='utf-8'))
    for record in records:
        if record.get('judge_status')=='ok':
            validate_verdict(Verdict.model_validate(record['judgment']),record['passages'])
    output.mkdir(parents=True,exist_ok=False)
    for name in ['per-query.json','human-review.json','calls.jsonl']:
        shutil.copyfile(source/name,output/name)
    report.update(summary=substantive_summary(records),metric_definition='substantive-answer-claims-only-v2',
                  source_run=source.relative_to(ROOT).as_posix(),recomputed_without_api_calls=True,
                  manifest=manifest([source/'report.json',source/'per-query.json',source/'calls.jsonl',
                                     Path(__file__).resolve(),ROOT/'evaluation/faithfulness.py']))
    report['usage']['note']+=' This report is an offline metric recomputation of the linked source run, not new API usage.'
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report['summary'],indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args();run(args.source,args.output)
