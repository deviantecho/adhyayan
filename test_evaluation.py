import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import faiss
import numpy as np

from scripts.retrieval import search
from evaluation.benchmark import rank_metrics, wilson, BM25
from evaluation.live import consume_sse
from evaluation.score_reviews import score, compare


def corpus(vectors, subjects):
    index = faiss.IndexFlatIP(2)
    index.add(np.asarray(vectors, dtype="float32"))
    chunks = [dict(subject=s, chapter_file="chapter1", section=str(i),
                   text="plants sunlight" if s == "science" else "triangle geometry")
              for i, s in enumerate(subjects)]
    return index, chunks


class RetrievalTests(unittest.TestCase):
    def test_threshold_uses_requested_subject(self):
        index, chunks = corpus([[1, 0], [0.2, 0.98]], ["mathematics", "science"])
        self.assertEqual(search(index, chunks, [1, 0], "Science")[0], [])
        self.assertEqual(search(index, chunks, [1, 0], "Science", strategy="legacy")[0], [1])

    def test_subject_search_not_limited_to_global_fifteen(self):
        index, chunks = corpus([[1, 0]]*16+[[0.9, 0.1]], ["mathematics"]*16+["science"])
        self.assertEqual(search(index, chunks, [1, 0], "Science")[0], [16])
        self.assertEqual(search(index, chunks, [1, 0], "Science", strategy="legacy")[0], [])

    def test_small_index_has_no_negative_index_duplicates(self):
        index, chunks = corpus([[1, 0]], ["science"])
        self.assertEqual(search(index, chunks, [1, 0])[0], [0])

    def test_preliminary_pages_not_used_as_chapter_evidence(self):
        index, chunks = corpus([[1, 0], [0.8, 0.2]], ["science"]*2)
        chunks[0]["chapter_file"] = "prelims"
        self.assertEqual(search(index, chunks, [1, 0])[0], [1])

    def test_index_metadata_mismatch_fails(self):
        index, chunks = corpus([[1, 0]], ["science"])
        with self.assertRaises(ValueError):
            search(index, [], [1, 0])


class MetricTests(unittest.TestCase):
    def test_miss_and_reciprocal_rank(self):
        _, chunks = corpus([[1, 0], [0, 1]], ["science"]*2)
        self.assertEqual(rank_metrics([0, 1], chunks, [chunks[1]])["reference_section_mrr_at_5"], 0.5)
        self.assertEqual(rank_metrics([], chunks, [chunks[1]])["reference_section_hit_at_5"], 0)

    def test_confidence_not_one_for_small_perfect_sample(self):
        lo, hi = wilson(12, 12)
        self.assertLess(lo, 0.8)
        self.assertAlmostEqual(hi, 1)

    def test_lexical_baseline_respects_subject(self):
        _, chunks = corpus([[1, 0], [0, 1]], ["science", "mathematics"])
        bm = BM25(chunks)
        self.assertEqual(bm.search("plants sunlight", chunks, "Science"), [0])
        self.assertEqual(bm.search("plants sunlight", chunks, "Mathematics"), [])


class StreamingMeasurementTests(unittest.TestCase):
    def consume(self, events):
        ticks = iter(range(1, len(events)+2))
        return consume_sse(["data: "+json.dumps(e) for e in events], 0, lambda: next(ticks))

    def test_metadata_and_empty_content_are_not_first_content(self):
        result = self.consume([dict(type="metadata", sources=["a"]), dict(type="content", content=""),
                               dict(type="content", content="Hello"), dict(type="done")])
        self.assertEqual(result["first_event_ms"], 1000)
        self.assertEqual(result["first_content_ms"], 3000)
        self.assertEqual(result["status"], "ok")

    def test_truncated_stream_is_not_success(self):
        self.assertEqual(self.consume([dict(type="content", content="Hi")])["status"], "incomplete")

    def test_error_after_content_is_not_success(self):
        result = self.consume([dict(type="content", content="Hi"), dict(type="error", error="Provider failed"), dict(type="done")])
        self.assertEqual(result["status"], "error")

    def test_refusal_is_not_provider_success_or_ttft(self):
        result = self.consume([dict(type="error", error="I could not find this information in the NCERT data.")])
        self.assertEqual(result["status"], "refused")
        self.assertIsNone(result["first_content_ms"])


class ReviewTests(unittest.TestCase):
    def review(self, unsupported=False):
        return dict(dataset_sha256="a", records=[dict(id="q1-r0", question="q", kind="in_domain",
            status="ok", reviewer="Human", evidence_notes="Checked source passage",
            unsupported_factual_claim=unsupported, appropriate_refusal=False)])

    def test_unreviewed_and_failed_answers_cannot_score(self):
        for key, value in [("reviewer", ""), ("unsupported_factual_claim", None), ("status", "error")]:
            data = self.review()
            data["records"][0][key] = value
            with self.assertRaises(ValueError):
                score(data)

    def test_relative_change_and_zero_baseline(self):
        self.assertEqual(compare(self.review(), self.review(True))["relative_reduction_percent"], 100)
        self.assertIsNone(compare(self.review(), self.review())["relative_reduction_percent"])

    def test_mismatched_pairs_rejected(self):
        changed = self.review()
        changed["records"][0]["question"] = "different"
        with self.assertRaises(ValueError):
            compare(changed, self.review())


class EngineIntegrationTests(unittest.TestCase):
    """Actual engine retrieval with a mocked generator, never model-quality evidence."""
    def test_both_answer_paths_use_the_same_sources(self):
        from scripts import rag_engine as engine
        provider = Mock()
        provider.generate.return_value = "<KEY_IDEA>A test.</KEY_IDEA><EXPLANATION>Details.</EXPLANATION>"
        provider.generate_stream.return_value = iter([provider.generate.return_value])
        question = "How do plants manufacture food using sunlight?"
        with patch.object(engine, "llm_provider", provider):
            answer, sources, details, _ = engine.ask_question(question, [], "Science")
            events = list(engine.ask_question_stream(question, [], "Science"))
        self.assertTrue(answer)
        metadata = next(e for e in events if e["type"] == "metadata")
        self.assertEqual(metadata["sources"], sources)
        self.assertEqual(metadata["retrieval_details"], details)
        self.assertEqual(events[-1]["type"], "done")
        self.assertTrue(any("Life Processes" in s for s in sources))
        self.assertEqual(provider.generate.call_count, 1)
        self.assertEqual(provider.generate_stream.call_count, 1)

    def test_refusal_does_not_call_the_generator(self):
        from scripts import rag_engine as engine
        provider = Mock()
        with patch.object(engine, "llm_provider", provider), patch.object(engine, "search", return_value=([], [], 0)):
            self.assertEqual(engine.ask_question("question", [], "Science")[1], [])
            self.assertEqual(list(engine.ask_question_stream("question", [], "Science"))[0]["type"], "error")
        provider.generate.assert_not_called()
        provider.generate_stream.assert_not_called()

    def test_chapter_maps_match_indexed_textbooks(self):
        from scripts import rag_engine as engine
        self.assertEqual(engine.get_chapter_name("science", "chapter5"), "Life Processes")
        self.assertEqual(engine.get_chapter_name("science", "chapter6"), "Control and Coordination")
        self.assertEqual(engine.get_chapter_name("mathematics", "chapter14"), "Probability")
        chunks = json.loads(Path("data/chunk_metadata.json").read_text(encoding="utf-8"))
        for subject, mapping in [("science", engine.SCIENCE_CHAPTERS), ("mathematics", engine.MATH_CHAPTERS)]:
            actual = {c["chapter_file"] for c in chunks if c["subject"] == subject and c["chapter_file"].startswith("chapter")}
            self.assertEqual(set(mapping), actual)


if __name__ == "__main__":
    unittest.main()
