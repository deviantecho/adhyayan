"""Resume fixed-set model experiments with source-ID evidence and durable checkpoints.

python -m evaluation.complete_experiments --output-prefix evaluation/results/completion-v2 --prepare-only
Remove --prepare-only to make bounded API requests. Re-run the same command to resume.
"""
import argparse
from functools import cached_property
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from evaluation.benchmark import digest, distribution, manifest, rank_metrics
from evaluation.evidence_spans import (catalog, resolve_grades, resolve_verdict,
    SpanGrades, SpanVerdict, EVIDENCE_RULES)
from evaluation.faithfulness import CASE_IDS, summarize
from evaluation.metrics import score_run
from evaluation.model_client import measured_client
from evaluation.pooled_judgments import verify_source_corpus
from scripts.query_rewriting import rewrite_prompt

ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    'ultra': 'nvidia/nemotron-3-ultra-550b-a55b:free',
    'super-vl': 'nvidia/nemotron-3.5-super-vl:free',
    'ernie': 'baidu/ernie-5.5-flash-preview:free',
}
POOL = ROOT/'evaluation/results/2026-11-30-openrouter-ultra-graded'
SOURCES = [ROOT/name for name in [
    'evaluation/complete_experiments.py', 'evaluation/evidence_spans.py',
    'evaluation/model_client.py', 'evaluation/faithfulness.py', 'evaluation/metrics.py',
    'evaluation/pooled_judgments.py', 'evaluation/benchmark.py',
    'evaluation/questions.json', 'evaluation/conversations.json',
    'scripts/rag_engine.py', 'scripts/query_rewriting.py', 'scripts/retrieval.py',
    'scripts/answer_schema.py', 'data/runtime_metadata.json', 'data/faiss_index.bin',
]] + [POOL/name for name in ['worksheet.json', 'scoped-run.json', 'bm25-run.json']]


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    temporary.replace(path)


class Checkpoint:
    def __init__(self, output, config, source_manifest):
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.path = self.output/'checkpoint.json'
        identity = dict(config=config, sources=source_manifest['source_sha256'])
        fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        if self.path.exists():
            self.state = read(self.path)
            if self.state['fingerprint'] != fingerprint:
                raise ValueError('Resume configuration, code, or corpus changed; choose a new output prefix')
        else:
            if any(self.output.iterdir()):
                raise ValueError('Existing output without a checkpoint; choose a new output prefix')
            self.state = dict(fingerprint=fingerprint, config=config, manifest=source_manifest,
                              records={}, events=[], blocked_reason=None)
            self.save()

    def save(self):
        write(self.path, self.state)

    def event(self, case_id, stage, status, error=None):
        self.state['events'].append(dict(case_id=case_id, stage=stage, status=status,
                                         error_type=type(error).__name__ if error else None))
        self.save()


class StopCampaign(RuntimeError):
    pass


class RequestBudget:
    def __init__(self, remaining):
        self.remaining = remaining

    def call(self, client, prompt, **kwargs):
        if self.remaining <= 0:
            raise StopCampaign('Configured API request budget reached')
        before = len(client.records)
        try:
            return client.complete(prompt, **kwargs)
        except Exception as error:
            if client.quota_blocked or getattr(client, 'access_blocked', False):
                raise StopCampaign('Provider quota or API access blocked; resume after access is restored') from error
            raise
        finally:
            self.remaining -= len(client.records)-before


class Context:
    def __init__(self):
        self.conversations = read(ROOT/'evaluation/conversations.json')
        self.questions = {q['id']: q for q in read(ROOT/'evaluation/questions.json')['cases']}
        self.chunks = read(ROOT/'data/runtime_metadata.json')['chunks']
        self.worksheet = read(POOL/'worksheet.json')
        verify_source_corpus(read(ROOT/'evaluation/results/2026-11-30/report.json'), self.chunks)
        if self.worksheet['corpus_sha256'] != digest(ROOT/'data/runtime_metadata.json'):
            raise ValueError('Frozen pool corpus mismatch')
        self.rankings = {name: read(POOL/f'{name}-run.json') for name in ['scoped', 'bm25']}

    @cached_property
    def retriever(self):
        import faiss
        from scripts.retrieval import QueryEmbedder
        embedder = QueryEmbedder(cache_dir=str(ROOT/'tmp/model-cache'), local_files_only=True)
        embedder.encode('warmup')
        return faiss.read_index(str(ROOT/'data/faiss_index.bin')), embedder

    def retrieve(self, case, query, strategy, rewrite_ms=0, status='ok'):
        from scripts.retrieval import search
        index, embedder = self.retriever
        start = perf_counter()
        ids, scores, _ = search(index, self.chunks, embedder.encode(query), case['subject'])
        return dict(id=case['id'], strategy=strategy, question=case['question'], history=case['history'],
                    retrieval_query=query, status=status, rewrite_ms=rewrite_ms,
                    total_retrieval_ms=rewrite_ms+(perf_counter()-start)*1000,
                    retrieved=[dict(row=i, section=self.chunks[i]['section'], score=scores[n]) for n,i in enumerate(ids)],
                    **rank_metrics(ids, self.chunks, case['gold_sections']))

    @cached_property
    def baselines(self):
        rows = []
        for case in self.conversations['cases']:
            rows.append(self.retrieve(case, case['question'], 'raw'))
            query = '\n'.join(m['content'] for m in case['history'][-6:])+'\n'+case['question']
            rows.append(self.retrieve(case, query, 'history_concat'))
        return rows

    @cached_property
    def engine(self):
        os.environ.setdefault('FASTEMBED_CACHE_PATH', str(ROOT/'tmp/model-cache'))
        from scripts import rag_engine
        return rag_engine


def judge(client, budget, prompt, schema, validate, phase, cap):
    for attempt in range(2):
        client.phase = phase+('_repair' if attempt else '')
        raw = budget.call(client, prompt, schema=schema, max_output_tokens=cap)
        try:
            return validate(schema.model_validate_json(raw))
        except ValueError:
            if attempt:
                raise
            prompt += '\nPrevious output failed local schema/source-ID validation. Return the full corrected object, using only supplied IDs. Previous output:\n'+raw


def seed_answers(checkpoint, source, context):
    """Reuse only completed generations, never old judge labels or truncated output."""
    if checkpoint.state['records']:
        return
    source = Path(source).resolve()
    report = read(source/'report.json')
    config = checkpoint.state['config']
    if report['config']['generator'] != config['model']:
        raise ValueError('Seed answers were generated by another model')
    for name in ['data/runtime_metadata.json', 'data/faiss_index.bin', 'evaluation/questions.json',
                 'scripts/rag_engine.py', 'scripts/query_rewriting.py']:
        if report['manifest']['source_sha256'][name] != digest(ROOT/name):
            raise ValueError('Seed generation corpus, questions, or production code changed')
    rows = [json.loads(line) for line in (source/'per-query.jsonl').read_text(encoding='utf-8').splitlines()]
    if len(rows) != len(CASE_IDS) or {r['id'] for r in rows} != set(CASE_IDS):
        raise ValueError('Seed answer cohort differs from the fixed case set')
    for row in rows:
        if row['status'] not in {'generated','retrieval_refusal'}:
            continue
        if row['question'] != context.questions[row['id']]['question']:
            raise ValueError('Seed question mismatch')
        for passage in row['passages']:
            index = int(passage['id'].removeprefix('row:'))
            if passage['text'] != context.chunks[index]['text']:
                raise ValueError('Seed source passage changed')
        keep = {k:row[k] for k in ['id','question','kind','status','answer','sources','passages','generation_ms']}
        keep.update(judge_status='pending', generation_origin=str(source.relative_to(ROOT)),
                    generation_token_cap=1024 if row['status']=='generated' else None)
        checkpoint.state['records'][row['id']] = keep
    checkpoint.event('cohort', 'seed_completed_generations', 'ok')


def execute(checkpoint, client, budget, context):
    state = checkpoint.state
    config = state['config']
    kind = config['experiment']
    cases = (context.conversations['cases'] if kind == 'rewrite' else
             context.worksheet['cases'] if kind == 'graded' else
             [context.questions[qid] for qid in CASE_IDS])
    for case in cases:
        qid = case['id']
        record = state['records'].setdefault(qid, dict(id=qid, question=case['question'], status='pending'))
        done = record.get('judge_status') == 'ok' if kind == 'faithfulness' else record['status'] == 'ok'
        if done:
            continue
        client.case_id = qid
        stage = kind
        start = perf_counter()
        try:
            if kind == 'rewrite':
                client.phase = 'query_rewrite'
                start = perf_counter()
                try:
                    query = budget.call(client, rewrite_prompt(case['question'], case['history']), max_output_tokens=192).strip()
                    if not query:
                        raise ValueError('Empty rewrite')
                    record.update(context.retrieve(case, query, 'llm_rewrite', (perf_counter()-start)*1000))
                except Exception:
                    record.update(context.retrieve(case, case['question'], 'llm_rewrite', (perf_counter()-start)*1000, 'fallback'))
                    raise
            elif kind == 'graded':
                documents = {d['doc_id']: d['text'] for d in case['documents']}
                excerpts = catalog(documents)
                prompt = EVIDENCE_RULES+'''
Grade every document once: 0 irrelevant; 1 related topic without useful answer evidence;
2 partially answers; 3 directly and substantially answers. Every positive grade requires
evidence_ids belonging to that document. Grade usefulness, not word overlap. No ranking
or retrieval strategy is provided. Give a concise rationale for each grade.
'''+json.dumps(dict(question=case['question'], document_ids=list(documents), excerpts=excerpts), ensure_ascii=False)
                resolved, labels = judge(client, budget, prompt, SpanGrades,
                    lambda value: resolve_grades(value, documents, excerpts), 'relevance_judge', config['judge_tokens'])
                record.update(status='ok', judgment=resolved, labels=labels, excerpts=excerpts)
            else:
                engine = context.engine
                if record['status'] not in {'generated', 'retrieval_refusal'}:
                    stage = 'generation';client.phase = 'answer_generation'
                    captured = [];actual_search = engine.search
                    def search_capture(*args, **kwargs):
                        result = actual_search(*args, **kwargs)
                        captured.extend(result[0]);return result
                    class Adapter:
                        def generate(self, prompt):
                            return budget.call(client, prompt, max_output_tokens=config['generation_tokens'])
                    start = perf_counter()
                    with patch.object(engine, 'llm_provider', Adapter()), patch.object(engine, 'search', side_effect=search_capture):
                        answer, sources, details, _ = engine.ask_question(case['question'], [], case['subject'])
                    record.update(kind=case['kind'], status='generated' if captured else 'retrieval_refusal',
                                  answer=answer, sources=sources, generation_ms=(perf_counter()-start)*1000,
                                  passages=[dict(id=f'row:{i}', text=engine.chunks[i]['text'], section=engine.chunks[i]['section']) for i in captured])
                    record.update(generation_origin='this_run', generation_token_cap=config['generation_tokens'] if captured else None)
                    checkpoint.event(qid, 'generation', 'ok')
                stage = 'judge'
                excerpts = catalog({p['id']:p['text'] for p in record['passages']})
                prompt = EVIDENCE_RULES+'''
Audit every factual claim in the answer, including equations and examples. Mark each
supported, contradicted, or unsupported by the supplied source excerpts. Correct outside
knowledge is still unsupported. Supported claims require source evidence_ids. Cite exact
counterevidence for contradictions. A refusal alone has no factual claims and is not
perfect faithfulness. Determine answerability only from the supplied excerpts.
'''+json.dumps(dict(question=case['question'], answer=record['answer'], excerpts=excerpts), ensure_ascii=False)
                judgment = judge(client, budget, prompt, SpanVerdict,
                    lambda value: resolve_verdict(value, record['passages'], excerpts), 'faithfulness_judge', config['judge_tokens'])
                record.update(judge_status='ok', judgment=judgment, excerpts=excerpts)
            record.pop('error_type', None)
            record.pop('judge_error_type', None)
            checkpoint.event(qid, stage, 'ok')
        except Exception as error:
            if kind == 'faithfulness' and stage == 'judge':
                record.update(judge_status='error', judge_error_type=type(error).__name__)
            else:
                record.update(status='fallback' if kind == 'rewrite' else 'error', error_type=type(error).__name__)
                if kind == 'faithfulness':
                    record.update(judge_status='not_attempted', generation_ms=(perf_counter()-start)*1000)
            checkpoint.event(qid, stage, 'error', error)
            if isinstance(error, StopCampaign):
                state['blocked_reason'] = str(error);checkpoint.save()
                raise
        print(f"{config['model']} {kind} {qid}: {record.get('judge_status', record['status'])}", flush=True)


def publish(checkpoint, client, context):
    state = checkpoint.state;out = checkpoint.output;config = state['config'];kind = config['experiment']
    records = list(state['records'].values())
    log = out/'calls.jsonl'
    # Summary includes every previous attempt, including failed calls before resumption.
    client.records = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
    planned = len(context.conversations['cases']) if kind == 'rewrite' else len(context.worksheet['cases']) if kind == 'graded' else len(CASE_IDS)
    completed = sum(r.get('judge_status') == 'ok' if kind == 'faithfulness' else r['status'] == 'ok' for r in records)
    completion = dict(planned=planned, completed=completed, attempted=len(records),
                      status='complete' if completed == planned else 'blocked' if state['blocked_reason'] else 'incomplete',
                      blocked_reason=state['blocked_reason'])
    common = dict(schema_version=2, completion=completion, config=config, usage=client.summary(), manifest=state['manifest'])
    if kind == 'rewrite':
        if 'baselines' not in state:
            state['baselines']=context.baselines
            checkpoint.save()
        rows = state['baselines']+[r for r in records if 'retrieved' in r]
        strategies = {}
        for name in sorted({r['strategy'] for r in rows}):
            selected = [r for r in rows if r['strategy'] == name]
            strategies[name] = dict(n=len(selected), hits_at_5=sum(r['reference_section_hit_at_5'] for r in selected),
                mrr_at_5=sum(r['reference_section_mrr_at_5'] for r in selected)/len(selected),
                fallback_count=sum(r['status'] != 'ok' for r in selected),
                rewrite_ms=distribution([r['rewrite_ms'] for r in selected]),
                total_retrieval_ms=distribution([r['total_retrieval_ms'] for r in selected]))
        report = dict(**common, experiment='query_rewriting', strategies=strategies,
                      provenance=context.conversations['provenance']+' Resumable run; completion counts successful rewrites, not fallback retrieval. Baseline rows are shared within this campaign process.')
        write(out/'per-query.json', rows)
    elif kind == 'graded':
        valid = [r for r in records if r['status'] == 'ok']
        qrels = dict(corpus_sha256=context.worksheet['corpus_sha256'], scope='pooled', assessor_type='llm',
                     assessor=f"{config['model']} source-ID judge", status='machine_labeled' if completed == planned else 'unreviewed',
                     queries={r['id']:r['labels'] for r in valid})
        report = dict(**common, experiment='graded_retrieval', status='complete' if completed == planned else 'needs_labels',
            scope='Automated pooled passage judgments with exact source-ID evidence. No human validation; only complete fixed sets are scored.',
            attempted_queries=planned, labeled_queries=completed,
            pooled_documents=sum(len(p['documents']) for p in context.worksheet['cases']),
            errors=[dict(id=r['id'], error_type=r.get('error_type')) for r in records if r['status'] != 'ok'],
            strategies={s:score_run(qrels, ranking) for s,ranking in context.rankings.items()} if completed == planned else None)
        write(out/'qrels.json', qrels);write(out/'worksheet.json', context.worksheet)
        write(out/'judgments.json', [dict(id=r['id'], **r['judgment']) for r in valid])
        for name,ranking in context.rankings.items():write(out/f'{name}-run.json', ranking)
    else:
        report = dict(**common, experiment='faithfulness', summary=summarize(records))
        write(out/'per-query.json', records)
        write(out/'human-review.json', [dict(**r, human_reviewer='', human_supported=None, human_evidence_notes='') for r in records])
    report['usage']['note'] += ' API costs include all saved attempts. Wall timings may include deliberate request pacing. Same-model judging is not independent human validation.'
    write(out/'report.json', report)
    return completion


def run(args):
    context = Context();source_manifest = manifest(SOURCES)
    budget = RequestBudget(args.max_calls);tasks = [];progress = []
    prefix = Path(args.output_prefix)
    for alias in args.models:
        for kind in args.experiments:
            out = prefix.with_name(prefix.name+f'-{alias}-{kind}')
            client = measured_client(out, provider='openai-compatible', model=MODELS[alias], max_calls=args.max_calls)
            config = dict(protocol='source-excerpt-ids-v2', experiment=kind, model=MODELS[alias],
                          provider=client.provider, endpoint=client.endpoint,
                          request_options=client.request_options, min_interval_seconds=client.min_interval,
                          generation_tokens=4096, judge_tokens=8192, rewrite_tokens=192,
                          timeout_seconds=float(os.getenv('EVAL_TIMEOUT_SECONDS','120')),
                          same_model_bias=kind=='faithfulness', production_rag_function=kind=='faithfulness')
            if args.seed_answers and kind=='faithfulness':
                source=Path(args.seed_answers).resolve()
                config['seed_answers']=str(source.relative_to(ROOT))
                config['seed_sha256']={name:digest(source/name) for name in ['report.json','per-query.jsonl','calls.jsonl']}
                config['generation_policy']='Reuse completed source answers at their original cap; regenerate failed cases at 4096. All cases receive fresh source-ID judgments.'
            checkpoint = Checkpoint(out, config, source_manifest)
            if args.seed_answers and kind=='faithfulness':seed_answers(checkpoint, args.seed_answers, context)
            tasks.append((checkpoint, client))
            progress.append(dict(run=out.name, **publish(checkpoint, client, context)))
            # publish reads historical calls for accounting; live budget is per invocation.
            client.records=[]
    prefix.mkdir(parents=True, exist_ok=True)
    write(prefix/'campaign.json', dict(models={a:MODELS[a] for a in args.models}, runs=progress, live_call_budget=args.max_calls))
    if args.prepare_only:
        print('Prepared resumable runs without API requests.');return
    for index,(checkpoint,client) in enumerate(tasks):
        checkpoint.state['blocked_reason']=None
        stopped=False
        try:
            execute(checkpoint, client, budget, context)
        except StopCampaign:
            stopped=True
        finally:
            checkpoint.save()
            progress[index].update(publish(checkpoint, client, context))
            write(prefix/'campaign.json', dict(models={a:MODELS[a] for a in args.models}, runs=progress,
                live_call_budget=args.max_calls, calls_used_this_invocation=args.max_calls-budget.remaining))
        if stopped:
            print(checkpoint.state['blocked_reason'], flush=True)
            return


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-prefix', required=True)
    parser.add_argument('--models', nargs='+', choices=MODELS, default=list(MODELS))
    parser.add_argument('--experiments', nargs='+', choices=['rewrite','graded','faithfulness'], default=['rewrite','graded','faithfulness'])
    parser.add_argument('--max-calls', type=int, default=180)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--seed-answers', help='Prior fixed-case faithfulness run; reuse complete generations only, with explicit provenance')
    args=parser.parse_args()
    if args.max_calls < 1 or len(args.models) != len(set(args.models)) or len(args.experiments) != len(set(args.experiments)):
        parser.error('Use a positive call budget and unique models/experiments')
    run(args)
