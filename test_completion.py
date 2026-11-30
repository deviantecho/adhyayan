import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from evaluation.evidence_spans import catalog,resolve,SpanGrades,SpanVerdict,resolve_grades,resolve_verdict
from evaluation.complete_experiments import Checkpoint,RequestBudget,StopCampaign,execute
from evaluation.finalize_audit import refusal_control,REFUSAL
from evaluation.faithfulness_report import substantive_summary


class EvidenceTests(unittest.TestCase):
    def test_refusal_claims_cannot_inflate_primary_support_score(self):
        def row(refusal,verdicts):
            return dict(status='generated',judge_status='ok',generation_ms=1,judgment_method='llm',
                judgment=dict(is_refusal=refusal,claims=[dict(verdict=v) for v in verdicts]))
        result=substantive_summary([row(False,['supported','unsupported']),row(True,['supported','supported','supported'])])
        self.assertEqual(result['supported_claim_fraction'],0.5)
        self.assertEqual(result['claims'],2)
        self.assertEqual(result['excluded_refusal_claims'],3)
        self.assertIsNone(substantive_summary([row(True,['supported'])])['supported_claim_fraction'])

    def test_refusal_control_only_accepts_exact_empty_context_fallback(self):
        valid=dict(status='retrieval_refusal',answer=REFUSAL,passages=[],sources=[])
        self.assertEqual(refusal_control(valid)['claims'],[])
        for changes in [dict(answer='A factual answer.'),dict(status='generated'),dict(passages=[{'text':'evidence'}]),dict(sources=['source'])]:
            with self.assertRaises(ValueError):refusal_control(dict(valid,**changes))

    def test_excerpts_cover_source_and_preserve_ocr(self):
        text='OCR  tyypo\nalpha beta gamma delta epsilon zeta eta theta'
        spans=catalog({'row:2':text},words=4,overlap=1)
        coverage=set()
        for item in spans.values():
            self.assertEqual(item['text'],text[item['start']:item['end']])
            coverage.update(range(item['start'],item['end']))
        self.assertTrue(all(i in coverage for i,ch in enumerate(text) if not ch.isspace()))

    def test_wrong_document_unknown_and_duplicate_ids_rejected(self):
        spans=catalog({'a':'The mass remains constant.','b':'A different fact.'})
        aid=next(iter(spans))
        for ids,doc in [([aid],'b'),(['invented'],'a'),([aid,aid],'a')]:
            with self.assertRaises(ValueError):resolve(ids,spans,doc)

    def test_positive_relevance_needs_own_document_evidence(self):
        docs={'a':'The mass remains constant.'};spans=catalog(docs)
        data=dict(judgments=[dict(doc_id='a',grade=3,rationale='Answers directly',evidence_ids=list(spans))])
        resolved,labels=resolve_grades(SpanGrades.model_validate(data),docs,spans)
        self.assertEqual(labels,{'a':3})
        self.assertEqual(resolved['judgments'][0]['evidence_quote'],docs['a'])
        data['judgments'][0]['evidence_ids']=[]
        with self.assertRaises(ValueError):resolve_grades(SpanGrades.model_validate(data),docs,spans)

    def test_supported_claim_requires_real_source_but_unsupported_is_retained(self):
        passages=[dict(id='a',text='The mass remains constant.')]
        spans=catalog({'a':passages[0]['text']})
        value=SpanVerdict.model_validate(dict(is_refusal=False,answerable_from_context=True,overall_reason='Audited',claims=[
            dict(text='Mass is conserved.',verdict='supported',reason='Established by the excerpt',evidence_ids=list(spans)),
            dict(text='Temperature is constant.',verdict='unsupported',reason='Not established',evidence_ids=[])]))
        resolved=resolve_verdict(value,passages,spans)
        self.assertEqual(resolved['claims'][0]['evidence_quotes'],['The mass remains constant.'])
        self.assertEqual(resolved['claims'][1]['verdict'],'unsupported')
        value.claims[0].evidence_ids=[]
        with self.assertRaises(ValueError):resolve_verdict(value,passages,spans)


class ResumeTests(unittest.TestCase):
    def test_checkpoint_keeps_successes_and_rejects_changed_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            checkpoint=Checkpoint(temp,{'model':'fixed'},{'source_sha256':{'corpus':'abc'}})
            checkpoint.state['records']['q']={'status':'ok'};checkpoint.save()
            again=Checkpoint(temp,{'model':'fixed'},{'source_sha256':{'corpus':'abc'}})
            self.assertEqual(again.state['records']['q']['status'],'ok')
            with self.assertRaises(ValueError):Checkpoint(temp,{'model':'other'},{'source_sha256':{'corpus':'abc'}})
            with self.assertRaises(ValueError):Checkpoint(temp,{'model':'fixed'},{'source_sha256':{'corpus':'changed'}})

    def test_budget_counts_failed_requests_and_stops_on_quota(self):
        class Client:
            records=[];quota_blocked=False;access_blocked=False
            def complete(self,*args,**kwargs):
                self.records.append({'status':'error'});self.quota_blocked=True
                raise RuntimeError('HTTP 429')
        budget=RequestBudget(2);client=Client()
        with self.assertRaises(StopCampaign):budget.call(client,'prompt')
        self.assertEqual(budget.remaining,1)
        with self.assertRaises(StopCampaign):RequestBudget(0).call(client,'prompt')
        self.assertEqual(len(client.records),1)

    def test_resume_rejudges_saved_answer_without_regenerating(self):
        with tempfile.TemporaryDirectory() as temp:
            config={'experiment':'faithfulness','model':'test','judge_tokens':8192,'generation_tokens':4096}
            checkpoint=Checkpoint(temp,config,{'source_sha256':{}})
            checkpoint.state['records']['q']=dict(id='q',question='Why?',status='generated',answer='Mass is conserved.',
                passages=[{'id':'a','text':'The mass remains constant.'}],generation_ms=1,judge_status='error')
            spans=catalog({'a':'The mass remains constant.'})
            result=dict(is_refusal=False,answerable_from_context=True,overall_reason='Supported',claims=[dict(
                text='Mass is conserved.',verdict='supported',reason='Source states conservation',evidence_ids=list(spans))])
            class Client:
                records=[];quota_blocked=False;access_blocked=False
                def complete(self,*args,**kwargs):
                    self.records.append({'status':'ok'});return json.dumps(result)
            # Access to an engine would be needed for new generation, but no methods should run here.
            context=SimpleNamespace(questions={'q':{'id':'q','question':'Why?','kind':'in_domain'}},engine=object())
            with patch('evaluation.complete_experiments.CASE_IDS',['q']):
                execute(checkpoint,Client(),RequestBudget(1),context)
            self.assertEqual(checkpoint.state['records']['q']['judge_status'],'ok')
            with patch('evaluation.complete_experiments.CASE_IDS',['q']):
                execute(checkpoint,Client(),RequestBudget(0),context)
            self.assertEqual(len(checkpoint.state['events']),1)


if __name__=='__main__':unittest.main()
