"""Offline tests for the runtime-metadata loader.

scripts.runtime_metadata only needs FAISS when writing metadata; loading
and compacting are standard-library only, so these run in CI without the
heavy runtime dependencies. The FAISS-bound write path stays covered by
test_optimizations.MetadataTests.
"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.runtime_metadata import FIELDS, compact_rows, load_runtime_metadata


def make_chunk(chunk_id=0, **overrides):
    chunk = {
        "subject": "science",
        "chapter_file": "chapter1",
        "section": "1.1",
        "chunk_id": chunk_id,
        "text": "H₂O is water.",
    }
    chunk.update(overrides)
    return chunk


class CompactRowsTests(unittest.TestCase):
    def test_keeps_only_runtime_fields_in_order(self):
        rows = [make_chunk(embedding=[1, 0], source_page=3)]
        compacted = compact_rows(rows)
        self.assertEqual(list(compacted[0]), list(FIELDS))
        self.assertNotIn("embedding", compacted[0])


class LoadRuntimeMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.index = self.root / "index.bin"
        self.index.write_bytes(b"fake index bytes")
        self.metadata = self.root / "metadata.json"

    def tearDown(self):
        self.temp.cleanup()

    def write_payload(self, chunks, schema_version=1, index_bytes=None):
        digest = hashlib.sha256(
            self.index.read_bytes() if index_bytes is None else index_bytes
        ).hexdigest()
        payload = {
            "schema_version": schema_version,
            "index_sha256": digest,
            "chunks": chunks,
        }
        self.metadata.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_loads_chunks_bound_to_the_index_hash(self):
        chunks = [make_chunk(0), make_chunk(1, text="CO₂ is carbon dioxide.")]
        self.write_payload(chunks)
        self.assertEqual(load_runtime_metadata(self.index, self.metadata, 2), chunks)

    def test_rejects_unsupported_schema_version(self):
        self.write_payload([make_chunk()], schema_version=2)
        with self.assertRaisesRegex(ValueError, "Unsupported runtime metadata schema"):
            load_runtime_metadata(self.index, self.metadata, 1)

    def test_rejects_metadata_for_a_different_index(self):
        self.write_payload([make_chunk()], index_bytes=b"some other index")
        with self.assertRaisesRegex(ValueError, "does not match the FAISS index"):
            load_runtime_metadata(self.index, self.metadata, 1)

    def test_rejects_count_mismatch(self):
        self.write_payload([make_chunk()])
        with self.assertRaisesRegex(ValueError, "count does not match"):
            load_runtime_metadata(self.index, self.metadata, 2)

    def test_rejects_rows_with_missing_or_extra_fields(self):
        missing = make_chunk()
        del missing["text"]
        self.write_payload([missing])
        with self.assertRaisesRegex(ValueError, "Invalid runtime metadata row"):
            load_runtime_metadata(self.index, self.metadata, 1)

        self.write_payload([make_chunk(embedding=[1, 0])])
        with self.assertRaisesRegex(ValueError, "Invalid runtime metadata row"):
            load_runtime_metadata(self.index, self.metadata, 1)

    def test_rejects_non_string_text_fields(self):
        self.write_payload([make_chunk(text=42)])
        with self.assertRaisesRegex(ValueError, "Invalid runtime metadata row"):
            load_runtime_metadata(self.index, self.metadata, 1)


if __name__ == "__main__":
    unittest.main()
