import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from evaluation.metrics import retrieval_metrics,score_run,worksheet_to_qrels
from evaluation.model_client import estimate_cost,MeasuredGemini,MeasuredOmniRoute,QuotaBlockedError,ProviderAccessBlockedError
from evaluation.pooled_judgments import Judgments,validate_judgments,verify_source_corpus
from evaluation.faithfulness import Verdict,validate_verdict,summarize
from evaluation.dashboard import build
from scripts.query_rewriting import rewrite_prompt


class GradedMetricsTests(unittest.TestCase):
    def test_known_graded_ranking(self):
        result=retrieval_metrics(['b','x','a'],{'a':3,'b':1,'c':2},3)
        self.assertAlmostEqual(result['recall'],2/3)
        self.assertEqual(result['reciprocal_rank'],1)
        self.assertAlmostEqual(result['ndcg'],(1+7/2)/(7+3/math.log2(3)+1/2))
        self.assertAlmostEqual(result['judged_fraction'],2/3)

    def test_empty_and_zero_relevance_not_perfect(self):
        self.assertEqual(retrieval_metrics([],{'a':1},5)['recall'],0)
        self.assertIsNone(retrieval_metrics(['a'],{'a':0},5)['ndcg'])
        self.assertIsNone(retrieval_metrics(['a'],{'a':0},5)['recall'])

    def test_duplicates_and_unknown_grades_fail(self):
        for ranking,labels in [(['a','a'],{'a':1}),(['a'],{'a':None}),(['a'],{'a':True})]:
            with self.assertRaises(ValueError):retrieval_metrics(ranking,labels,5)

    def test_unreviewed_and_misaligned_qrels_rejected(self):
        q=dict(corpus_sha256='a',scope='pooled',assessor_type='human',assessor='Reviewer',status='unreviewed',queries={'q':{'a':1}})
        run=dict(corpus_sha256='a',queries={'q':['a']})
        with self.assertRaises(ValueError):score_run(q,run)
        q['status']='reviewed'
        self.assertEqual(score_run(q,run)['averages']['recall']['value'],1)
        run['corpus_sha256']='other'
        with self.assertRaises(ValueError):score_run(q,run)

    def test_human_worksheet_requires_complete_labels(self):
        w=dict(corpus_sha256='a',scope='pooled',assessor_type='human',assessor='Person',status='reviewed',
               cases=[dict(id='q',documents=[dict(doc_id='a',grade=None,rationale='checked')])])
        with self.assertRaises(ValueError):worksheet_to_qrels(w)
        w['cases'][0]['documents'][0]['grade']=2
        self.assertEqual(worksheet_to_qrels(w)['queries'],{'q':{'a':2}})


class CostTests(unittest.TestCase):
    def test_cached_input_and_thinking_are_counted(self):
        pricing=json.loads(Path('evaluation/pricing.json').read_text())
        usage=dict(prompt_token_count=1000,cached_content_token_count=200,candidates_token_count=100,thoughts_token_count=50)
        cost,_=estimate_cost(usage,'gemini-2.5-flash',pricing,'2026-11-30')
        self.assertAlmostEqual(cost,(800*.3+200*.03+150*2.5)/1e6)
        self.assertIsNone(estimate_cost(usage,'gemini-2.5-flash',pricing,'2026-12-01')[0])
        self.assertIsNone(estimate_cost(usage,'unknown-model',pricing,'2026-11-30')[0])
        self.assertIsNone(estimate_cost(None,'gemini-2.5-flash',pricing,'2026-11-30')[0])


class ProviderSafeguardTests(unittest.TestCase):
    def client(self,path):
        with patch('evaluation.model_client.genai.Client'),patch.dict('os.environ',{'GEMINI_API_KEY':'test-only','EVAL_MIN_INTERVAL_SECONDS':'8'}):
            return MeasuredGemini(path,max_calls=2)

    def test_quota_stops_new_calls_and_does_not_log_exception_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            client=self.client(temp)
            error=RuntimeError('secret-credential-in-provider-message')
            error.code=429
            error.details={'error':{'message':'secret-credential','details':[{'violations':[{'quotaMetric':'daily','quotaId':'free'}]},{'retryDelay':'30s'}]}}
            client.client.models.generate_content.side_effect=error
            with self.assertRaises(RuntimeError):client.complete('test prompt')
            with self.assertRaises(QuotaBlockedError):client.complete('second prompt')
            self.assertEqual(client.client.models.generate_content.call_count,1)
            saved=(Path(temp)/'calls.jsonl').read_text()
            self.assertNotIn('secret-credential',saved)
            self.assertIn('quotaMetric',saved)
            self.assertIsNone(client.summary()['total_estimated_cost_usd'])
            self.assertEqual(client.summary()['attempts'],1)

    def test_pacing_and_budget_without_live_calls(self):
        with tempfile.TemporaryDirectory() as temp:
            client=self.client(temp)
            client.client.models.generate_content.return_value=SimpleNamespace(
                usage_metadata=None,model_version='unknown',text='answer',candidates=[SimpleNamespace(finish_reason='STOP')])
            with patch('evaluation.model_client.monotonic',side_effect=[100,102,108]),patch('evaluation.model_client.sleep') as sleeper:
                self.assertEqual(client.complete('first'),'answer')
                self.assertEqual(client.complete('second'),'answer')
                sleeper.assert_called_once_with(6)
            with self.assertRaisesRegex(RuntimeError,'budget'):client.complete('third')
            self.assertEqual(client.client.models.generate_content.call_count,2)
            self.assertIsNone(client.summary()['total_estimated_cost_usd'])

    def test_truncated_or_missing_completion_is_not_success(self):
        for candidates in [[],[SimpleNamespace(finish_reason='MAX_TOKENS')]]:
            with tempfile.TemporaryDirectory() as temp:
                client=self.client(temp)
                client.client.models.generate_content.return_value=SimpleNamespace(
                    usage_metadata=None,model_version='unknown',text='partial',candidates=candidates)
                with self.assertRaises(ValueError):client.complete('test')
                self.assertEqual(client.summary()['successes'],0)


class GatewayTests(unittest.TestCase):
    def client(self,path):
        with patch('evaluation.model_client.OpenAI'),patch('evaluation.model_client.load_dotenv'),patch.dict('os.environ',{
            'EVAL_BASE_URL':'https://example.test/v1','EVAL_API_KEY':'test-credential','EVAL_MODEL':'test-model','EVAL_MIN_INTERVAL_SECONDS':'0'}):
            return MeasuredOmniRoute(path,provider='openai-compatible',max_calls=2)

    def test_schema_usage_and_model_are_recorded_without_secret_or_double_counting(self):
        with tempfile.TemporaryDirectory() as temp:
            client=self.client(temp)
            usage=SimpleNamespace(model_dump=lambda:dict(prompt_tokens=100,completion_tokens=30,
                prompt_tokens_details={'cached_tokens':20},completion_tokens_details={'reasoning_tokens':10}))
            client.client.chat.completions.create.return_value=SimpleNamespace(model='reported-model',usage=usage,
                choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='{"judgments":[]}'))])
            client.complete('Grade this',schema=Judgments)
            sent=client.client.chat.completions.create.call_args.kwargs
            self.assertIn('JSON',sent['messages'][0]['content'])
            self.assertNotIn('response_format',sent)
            summary=client.summary()
            self.assertEqual(summary['output_tokens'],30)
            self.assertEqual(summary['reported_models'],['reported-model'])
            self.assertIsNone(summary['known_estimated_cost_usd'])
            self.assertIsNone(summary['total_estimated_cost_usd'])
            self.assertNotIn('test-credential',(Path(temp)/'calls.jsonl').read_text())

    def test_gateway_quota_stops_calls_and_keeps_usage_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            client=self.client(temp)
            error=RuntimeError('sensitive provider detail');error.status_code=429
            client.client.chat.completions.create.side_effect=error
            with self.assertRaises(RuntimeError):client.complete('first')
            with self.assertRaises(QuotaBlockedError):client.complete('second')
            self.assertEqual(client.client.chat.completions.create.call_count,1)
            self.assertEqual(client.summary()['usage_reported_calls'],0)
            self.assertNotIn('sensitive provider detail',(Path(temp)/'calls.jsonl').read_text())

    def test_remote_plaintext_or_credentials_in_url_rejected(self):
        for url in ['http://example.test/v1','https://user:password@example.test/v1','https://example.test/v1?key=secret']:
            with patch('evaluation.model_client.load_dotenv'),patch.dict('os.environ',{'EVAL_BASE_URL':url,'EVAL_MODEL':'m'}):
                with self.assertRaises(ValueError):MeasuredOmniRoute('.',provider='openai-compatible')

    def test_authentication_rejection_stops_remaining_calls(self):
        with tempfile.TemporaryDirectory() as temp:
            client=self.client(temp)
            error=RuntimeError('unauthorized');error.status_code=401
            client.client.chat.completions.create.side_effect=error
            with self.assertRaises(RuntimeError):client.complete('first')
            with self.assertRaises(ProviderAccessBlockedError):client.complete('second')
            self.assertEqual(client.client.chat.completions.create.call_count,1)

    def test_openrouter_reasoning_and_reported_cost_keep_unknown_failures(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch('evaluation.model_client.OpenAI'),patch('evaluation.model_client.load_dotenv'),patch.dict('os.environ',{
                'EVAL_BASE_URL':'https://openrouter.ai/api/v1','EVAL_API_KEY':'test-only','EVAL_MODEL':'test-model',
                'EVAL_REASONING_ENABLED':'false','EVAL_MIN_INTERVAL_SECONDS':'0'}):
                client=MeasuredOmniRoute(temp,provider='openai-compatible')
            usage=SimpleNamespace(model_dump=lambda:dict(prompt_tokens=10,completion_tokens=5,cost=0))
            client.client.chat.completions.create.return_value=SimpleNamespace(model='test-model',usage=usage,
                choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='answer'))])
            client.complete('first')
            self.assertEqual(client.client.chat.completions.create.call_args.kwargs['extra_body'],{'reasoning':{'enabled':False}})
            self.assertEqual(client.summary()['provider_reported_cost_usd'],0)
            self.assertIsNone(client.summary()['total_estimated_cost_usd'])
            client.client.chat.completions.create.side_effect=RuntimeError('failure')
            with self.assertRaises(RuntimeError):client.complete('second')
            self.assertIsNone(client.summary()['provider_reported_cost_usd'])
            self.assertEqual(client.summary()['known_provider_reported_cost_usd'],0)
            self.assertEqual(client.summary()['provider_reported_cost_calls'],1)

    def test_reasoning_option_rejects_unrecognized_gateway_or_invalid_value(self):
        for endpoint,option in [('https://example.test/v1','false'),('https://openrouter.ai/api/v1','maybe')]:
            with patch('evaluation.model_client.load_dotenv'),patch.dict('os.environ',{
                'EVAL_BASE_URL':endpoint,'EVAL_MODEL':'m','EVAL_REASONING_ENABLED':option}):
                with self.assertRaises(ValueError):MeasuredOmniRoute('.',provider='openai-compatible')


class JudgeValidationTests(unittest.TestCase):
    def test_historical_rows_cannot_be_rebound_to_changed_text(self):
        report=json.loads(Path('evaluation/results/2026-11-30/report.json').read_text())
        chunks=json.loads(Path('data/runtime_metadata.json').read_text(encoding='utf-8'))['chunks']
        verify_source_corpus(report,chunks)
        chunks[0]['text']='changed textbook content'
        with self.assertRaises(ValueError):verify_source_corpus(report,chunks)

    def test_relevance_requires_each_document_and_exact_evidence(self):
        result=Judgments.model_validate(dict(judgments=[dict(doc_id='a',grade=3,rationale='Direct evidence',evidence_quote='Plants use sunlight')]))
        self.assertEqual(validate_judgments(result,{'a':'Plants use sunlight to make food.'}),{'a':3})
        with self.assertRaises(ValueError):validate_judgments(result,{'a':'Different text'})
        with self.assertRaises(ValueError):validate_judgments(result,{'a':'Plants use sunlight','b':'Other'})

    def test_faithfulness_requires_source_quotes(self):
        v=Verdict.model_validate(dict(is_refusal=False,answerable_from_context=True,overall_reason='Supported',
            claims=[dict(text='Plants use sunlight.',verdict='supported',passage_ids=['p'],evidence_quotes=['Plants use sunlight'],reason='Exact support')]))
        validate_verdict(v,[dict(id='p',text='Plants use sunlight to make food.')])
        with self.assertRaises(ValueError):validate_verdict(v,[dict(id='p',text='No supporting text')])

    def test_refusal_does_not_manufacture_perfect_faithfulness(self):
        r=dict(status='retrieval_refusal',judge_status='ok',generation_ms=1,
               judgment=dict(is_refusal=True,claims=[],answerable_from_context=False))
        result=summarize([r])
        self.assertIsNone(result['supported_claim_fraction'])
        self.assertEqual(result['substantive_answers'],0)


class RewriteAndDashboardTests(unittest.TestCase):
    def test_failed_rewrites_are_marked_incomplete_in_dashboard(self):
        import evaluation.dashboard as dashboard
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);run=root/'failed-rewrite';run.mkdir()
            strategy=dict(n=12,hits_at_5=5,mrr_at_5=5/12,fallback_count=12,total_retrieval_ms={'p95':10})
            report=dict(experiment='query_rewriting',provenance='Fixed development cases',strategies={'llm_rewrite':strategy})
            (run/'report.json').write_text(json.dumps(report))
            with patch.object(dashboard,'ROOT',root): result=dashboard.collect(root)['runs'][0]
            self.assertIn('Incomplete',result['status'])
            self.assertTrue(all('fallbacks' in c['label'] for c in result['charts']))
            self.assertIn('not successful model rewriting',result['scope'])

    def test_rewrite_keeps_last_six_messages_and_question(self):
        history=[dict(role='user',content=f'message-{i}') for i in range(8)]
        prompt=rewrite_prompt('What about that?',history)
        self.assertNotIn('message-0',prompt)
        self.assertIn('message-2',prompt)
        self.assertIn('What about that?',prompt)

    def test_dashboard_escapes_script_end_in_recorded_text(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);run=root/'run';run.mkdir()
            report=dict(experiment='graded_retrieval',scope='</script><script>alert(1)</script>',
                        status='needs_labels',strategies=None,labeled_queries=0,attempted_queries=1,pooled_documents=2)
            (run/'report.json').write_text(json.dumps(report))
            # collect expects report paths under the repository for its provenance links.
            from unittest.mock import patch
            import evaluation.dashboard as dashboard
            original_root=dashboard.ROOT
            template=(original_root/'evaluation/dashboard_template.html').read_text(encoding='utf-8')
            (root/'evaluation').mkdir()
            (root/'evaluation/dashboard_template.html').write_text(template,encoding='utf-8')
            with patch.object(dashboard,'ROOT',root):build(root,root/'index.html')
            html=(root/'index.html').read_text(encoding='utf-8')
            self.assertNotIn('</script><script>alert(1)',html)
            self.assertIn('\\u003c/script\\u003e',html)


if __name__=='__main__':unittest.main()
