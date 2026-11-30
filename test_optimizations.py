import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import faiss
from fastapi.testclient import TestClient
import numpy as np

from scripts.runtime_metadata import compact_rows,load_runtime_metadata,write_runtime_metadata
from scripts.hybrid_retrieval import HybridRetriever


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.index=self.root/'index.bin'
        self.metadata=self.root/'metadata.json'
        index=faiss.IndexFlatIP(2)
        index.add(np.array([[1,0],[0,1]],dtype='float32'))
        faiss.write_index(index,str(self.index))
        self.rows=[dict(subject='science',chapter_file='chapter1',section='test',chunk_id=i,
                        text=f'Unicode preservation: H₂O {i}',embedding=vector)
                   for i,vector in enumerate([[1,0],[0,1]])]

    def tearDown(self):
        self.temp.cleanup()

    def test_lossless_round_trip_without_vectors(self):
        write_runtime_metadata(self.rows,self.index,self.metadata)
        self.assertEqual(load_runtime_metadata(self.index,self.metadata,2),compact_rows(self.rows))

    def test_stale_index_and_count_fail_closed(self):
        write_runtime_metadata(self.rows,self.index,self.metadata)
        with self.assertRaises(ValueError):
            load_runtime_metadata(self.index,self.metadata,3)
        self.index.write_bytes(self.index.read_bytes()+b'changed')
        with self.assertRaises(ValueError):
            load_runtime_metadata(self.index,self.metadata,2)

    def test_wrong_row_order_cannot_be_compacted(self):
        with self.assertRaises(ValueError):
            write_runtime_metadata(list(reversed(self.rows)),self.index,self.metadata)

    def test_schema_and_fields_rejected(self):
        write_runtime_metadata(self.rows,self.index,self.metadata)
        payload=json.loads(self.metadata.read_text(encoding='utf-8'))
        del payload['chunks'][0]['text']
        self.metadata.write_text(json.dumps(payload),encoding='utf-8')
        with self.assertRaises(ValueError):
            load_runtime_metadata(self.index,self.metadata,2)


class StreamTerminationTests(unittest.TestCase):
    def request(self,events):
        import api.main as api
        with patch.object(api,'ask_question_stream',return_value=iter(events)):
            response=TestClient(api.app).post('/api/chat',json=dict(message='test',stream=True))
        return [json.loads(line[5:].strip()) for line in response.text.splitlines() if line.startswith('data:')]

    def test_exhaustion_emits_error_not_fake_success(self):
        events=self.request([dict(type='content',content='partial')])
        self.assertEqual(events[-1]['type'],'error')
        self.assertIn('terminal',events[-1]['error'])

    def test_first_terminal_event_stops_stream(self):
        events=self.request([dict(type='done'),dict(type='content',content='must not leak')])
        self.assertEqual(events,[dict(type='done')])

    def test_error_does_not_turn_into_done(self):
        events=self.request([dict(type='error',error='failed'),dict(type='done')])
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['type'],'error')

    def test_nonstreaming_route_runs_off_event_loop(self):
        import api.main as api
        import asyncio
        def answer(*args):
            with self.assertRaises(RuntimeError):
                asyncio.get_running_loop()
            return 'answer',[],[],[]
        with patch.object(api,'ask_question',side_effect=answer):
            response=TestClient(api.app).post('/api/chat',json=dict(message='test'))
        self.assertEqual(response.status_code,200)

    def test_stream_advances_off_event_loop(self):
        import api.main as api
        import asyncio
        def stream(*args):
            with self.assertRaises(RuntimeError):
                asyncio.get_running_loop()
            yield dict(type='done')
        with patch.object(api,'ask_question_stream',side_effect=stream):
            response=TestClient(api.app).post('/api/chat',json=dict(message='test',stream=True))
        self.assertIn('done',response.text)


class ConcurrentEmbeddingTests(unittest.TestCase):
    def test_real_shared_model_parallel_results_match_serial(self):
        from scripts import rag_engine as engine
        questions=['What is photosynthesis?','Find the distance between two points.',
                   'Why does light bend in glass?','How do metals react with acids?']*2
        serial=[engine.embedding_model.encode(q) for q in questions]
        with ThreadPoolExecutor(max_workers=8) as pool:
            parallel=list(pool.map(engine.embedding_model.encode,questions))
        np.testing.assert_allclose(serial,parallel,atol=1e-6,rtol=1e-6)


class ProviderBudgetTests(unittest.TestCase):
    def test_both_adapters_receive_explicit_budgets(self):
        from scripts.llm.gemini_provider import GeminiProvider
        from scripts.llm.omniroute_provider import OmniRouteProvider
        with patch.dict('os.environ',{'LLM_TIMEOUT_SECONDS':'2.5','LLM_MAX_RETRIES':'2'}):
            with patch('scripts.llm.gemini_provider.genai.Client') as client:
                GeminiProvider('test')
                options=client.call_args.kwargs['http_options']
                self.assertEqual(options.timeout,2500)
                self.assertEqual(options.retry_options.attempts,3)
            with patch('scripts.llm.omniroute_provider.OpenAI') as client:
                OmniRouteProvider()
                self.assertEqual(client.call_args.kwargs['timeout'],2.5)
                self.assertEqual(client.call_args.kwargs['max_retries'],2)

    def test_invalid_budget_rejected(self):
        from scripts.llm.settings import request_budget
        for value in ['0','-1','nan','inf']:
            with patch.dict('os.environ',{'LLM_TIMEOUT_SECONDS':value}):
                with self.assertRaises(ValueError):
                    request_budget()

    def test_generation_failure_is_http_error(self):
        import api.main as api
        from scripts import rag_engine as engine
        with patch.object(engine.llm_provider,'generate',side_effect=RuntimeError('controlled provider failure')):
            response=TestClient(api.app).post('/api/chat',json=dict(message='What is photosynthesis?',stream=False))
        self.assertEqual(response.status_code,500)
        self.assertNotIn('answer',response.json())


class HybridTests(unittest.TestCase):
    def test_subject_scope_and_distance_semantics(self):
        from unittest.mock import Mock
        chunks=[dict(subject=s,chapter_file='chapter1',section='s',text=t) for s,t in
                [('science','plants sunlight'),('mathematics','triangle geometry'),('science','plants grow')]]
        index=faiss.IndexFlatIP(2)
        index.add(np.array([[1,0],[0,1],[0.6,0.8]],dtype='float32'))
        reranker=Mock()
        reranker.rerank.return_value=[-10,10]
        retriever=HybridRetriever(index,chunks,reranker)
        rows,scores,_=retriever.retrieve('plants',[1,0],'Science',mode='dense_rerank')
        self.assertEqual(rows,[2,0])
        np.testing.assert_allclose(scores,[0.6,1],atol=1e-6)
        self.assertEqual(retriever.lexical('triangle','Science'),[])

    def test_reranker_invalid_output_rejected(self):
        from unittest.mock import Mock
        chunks=[dict(subject='science',chapter_file='chapter1',section='s',text='plants')]
        index=faiss.IndexFlatIP(2)
        index.add(np.array([[1,0]],dtype='float32'))
        reranker=Mock()
        reranker.rerank.return_value=[float('nan')]
        with self.assertRaises(ValueError):
            HybridRetriever(index,chunks,reranker).retrieve('plants',[1,0],'Science',mode='dense_rerank')


if __name__=='__main__':
    unittest.main()
