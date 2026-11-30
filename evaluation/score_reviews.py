"""Score explicitly human-reviewed responses; optionally compare a paired baseline.

Never infer hallucination labels from source attachment, similarity, or refusals.
"""
import argparse
import json
from pathlib import Path


def score(document):
    records = document["records"]
    if not records or len({r["id"] for r in records}) != len(records):
        raise ValueError("Reviews need nonempty, unique attempt IDs")
    for r in records:
        if r["status"] not in {"ok", "refused"}:
            raise ValueError(f"{r['id']}: transport/incomplete failures are not hallucination-free answers")
        if not r["reviewer"].strip() or not r["evidence_notes"].strip():
            raise ValueError(f"{r['id']}: named reviewer and source-backed notes are required")
        if type(r["unsupported_factual_claim"]) is not bool or type(r["appropriate_refusal"]) is not bool:
            raise ValueError(f"{r['id']}: both review labels must be explicit booleans")
    n = len(records)
    failures = sum(r["unsupported_factual_claim"] for r in records)
    return dict(n=n, responses_with_unsupported_factual_claim=failures, hallucination_rate=failures/n,
                appropriate_refusals=sum(r["appropriate_refusal"] for r in records),
                note="Response-level rate on the reviewed question set; not atomic claim precision.")


def compare(candidate, baseline):
    current, prior = score(candidate), score(baseline)
    if candidate["dataset_sha256"] != baseline["dataset_sha256"]:
        raise ValueError("Paired comparisons require the same frozen question set")
    identity = lambda d: {(r["id"], r["question"], r["kind"]) for r in d["records"]}
    if identity(candidate) != identity(baseline):
        raise ValueError("Paired comparisons require identical questions and attempts")
    old, new = prior["hallucination_rate"], current["hallucination_rate"]
    return dict(candidate=current, baseline=prior, absolute_reduction_percentage_points=100*(old-new),
                relative_reduction_percent=100*(old-new)/old if old else None,
                note="Undefined relative reduction when baseline has zero failures. Keep raw counts and paired examples.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidate")
    p.add_argument("--baseline")
    args = p.parse_args()
    candidate = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    result = compare(candidate, json.loads(Path(args.baseline).read_text(encoding="utf-8"))) if args.baseline else score(candidate)
    print(json.dumps(result, indent=2))
