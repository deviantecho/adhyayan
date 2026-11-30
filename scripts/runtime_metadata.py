"""Compact, index-bound runtime metadata; document vectors remain in FAISS."""
import hashlib
import json
from pathlib import Path

FIELDS = ("subject", "chapter_file", "section", "chunk_id", "text")


def compact_rows(rows):
    return [{key: row[key] for key in FIELDS} for row in rows]


def write_runtime_metadata(rows, index_path, output_path):
    # Offline conversion must not bless mismatched row ordering with a new hash.
    import faiss
    import numpy as np
    index = faiss.read_index(str(index_path))
    if index.ntotal != len(rows):
        raise ValueError("Source metadata count does not match the index")
    if any("embedding" not in row for row in rows):
        raise ValueError("Conversion requires the original embedding-bearing metadata")
    stored = np.asarray([row["embedding"] for row in rows], dtype="float32")
    if stored.shape != (index.ntotal, index.d) or not np.array_equal(stored, index.reconstruct_n(0,index.ntotal)):
        raise ValueError("Source embeddings/row order do not match the index")
    payload = dict(schema_version=1,
                   index_sha256=hashlib.sha256(Path(index_path).read_bytes()).hexdigest(),
                   chunks=compact_rows(rows))
    Path(output_path).write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                                encoding="utf-8", newline="\n")


def load_runtime_metadata(index_path, metadata_path, expected_count):
    payload = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("Unsupported runtime metadata schema")
    if payload.get("index_sha256") != hashlib.sha256(Path(index_path).read_bytes()).hexdigest():
        raise ValueError("Runtime metadata does not match the FAISS index; rebuild both artifacts")
    chunks = payload["chunks"]
    if len(chunks) != expected_count:
        raise ValueError("Runtime metadata count does not match the index")
    for chunk in chunks:
        if set(chunk) != set(FIELDS) or not all(isinstance(chunk[k], str) for k in FIELDS if k != "chunk_id"):
            raise ValueError("Invalid runtime metadata row")
    return chunks


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    rows = json.loads((root / "data/chunk_metadata.json").read_text(encoding="utf-8"))
    target = root / "data/runtime_metadata.json"
    write_runtime_metadata(rows, root / "data/faiss_index.bin", target)
    print(f"Wrote {len(rows)} runtime rows in {target.stat().st_size} bytes")
