"""Measure real HTTP SSE responses and export a blank human-review worksheet.

This makes real provider calls through the chosen API. Start with --limit 3.
Provider/model labels are operator supplied; use the actual server configuration.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from time import perf_counter

import httpx

from evaluation.benchmark import digest, distribution


def consume_sse(lines, start, clock=perf_counter):
    result = dict(first_content_ms=None, first_event_ms=None, total_ms=None,
                  answer="", sources=[], retrieval_details=[], status="incomplete", error=None)
    done = False
    for line in lines:
        if not line.startswith("data:"):
            continue
        event = json.loads(line[5:].strip())
        elapsed = (clock()-start)*1000
        if result["first_event_ms"] is None:
            result["first_event_ms"] = elapsed
        if event.get("type") == "metadata":
            result["sources"] = event.get("sources", [])
            result["retrieval_details"] = event.get("retrieval_details", [])
        elif event.get("type") == "content" and event.get("content"):
            if result["first_content_ms"] is None:
                result["first_content_ms"] = elapsed
            result["answer"] += event["content"]
        elif event.get("type") == "error":
            error = event.get("error", "Unknown stream error")
            result["error"] = error
            result["status"] = "refused" if error == "I could not find this information in the NCERT data." else "error"
        elif event.get("type") == "done":
            done = True
    result["total_ms"] = (clock()-start)*1000
    if done and result["error"] is None:
        result["status"] = "ok" if result["answer"].strip() else "empty_answer"
    return result


def run(args):
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    dataset = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    cases = dataset["cases"]
    if args.kind != "all":
        cases = [q for q in cases if q["kind"] == args.kind]
    if args.limit:
        cases = cases[:args.limit]
    if not cases:
        raise ValueError("No matching cases")
    records = []
    with httpx.Client(timeout=httpx.Timeout(args.timeout), trust_env=False) as client:
        for repeat in range(args.repeats):
            for q in cases:
                start = perf_counter()
                result = dict(status="error", first_content_ms=None, first_event_ms=None,
                              answer="", sources=[], retrieval_details=[])
                try:
                    with client.stream("POST", args.endpoint, json=dict(message=q["question"],
                            chat_history=[], subject_filter=q["subject"], stream=True)) as response:
                        response.raise_for_status()
                        result.update(consume_sse(response.iter_lines(), start))
                except Exception as exc:
                    # Do not store response bodies, headers or URLs that might contain secrets.
                    result.update(status="error", error=type(exc).__name__, total_ms=(perf_counter()-start)*1000)
                result.update(id=f"{q['id']}-r{repeat}", case_id=q["id"], repeat=repeat,
                              question=q["question"], kind=q["kind"], gold_sections=q["gold_sections"],
                              answer_sha256=hashlib.sha256(result["answer"].encode()).hexdigest())
                records.append(result)
                # Save each attempt so interruption does not erase failures.
                with (output / "responses.jsonl").open("a" if len(records)>1 else "w", encoding="utf-8") as f:
                    f.write(json.dumps(result, ensure_ascii=False)+"\n")
                print(f"{result['id']}: {result['status']}", flush=True)
    completed = [r for r in records if r["status"] == "ok"]
    summary = dict(created_utc=datetime.now(timezone.utc).isoformat(),
        provider_model_label=args.provider_model, dataset_sha256=digest(args.questions),
        attempts=len(records), completed=len(completed),
        status_counts={s:sum(r["status"]==s for r in records) for s in sorted({r["status"] for r in records})},
        first_content_ms=distribution([r["first_content_ms"] for r in completed if r["first_content_ms"] is not None]),
        total_ms=distribution([r["total_ms"] for r in completed]),
        source_attachment_numerator=sum(bool(r["sources"]) for r in completed),
        source_attachment_denominator=len(completed),
        notes="Client-observed first nonempty SSE content, not metadata, model token timing or browser paint. "
              "Single client, empty history, no warmup excluded. Success-only latency must be read with failures. "
              "Source attachment does not establish citation correctness or faithfulness.")
    (output / "summary.json").write_text(json.dumps(summary,indent=2)+"\n", encoding="utf-8")
    review = [dict(**r, reviewer="", unsupported_factual_claim=None, appropriate_refusal=None,
                   evidence_notes="") for r in records]
    (output / "review.json").write_text(json.dumps(dict(dataset_sha256=digest(args.questions),
        provider_model_label=args.provider_model, records=review), indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--endpoint", default="http://127.0.0.1:8000/api/chat")
    p.add_argument("--questions", default="evaluation/questions.json")
    p.add_argument("--output", required=True)
    p.add_argument("--provider-model", required=True)
    p.add_argument("--kind", choices=["all", "in_domain", "out_of_domain"], default="all")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--timeout", type=float, default=120)
    args = p.parse_args()
    if args.limit < 0 or args.repeats < 1 or args.timeout <= 0:
        p.error("limit must be nonnegative; repeats and timeout must be positive")
    if (Path(args.output) / "responses.jsonl").exists():
        p.error("Use a new output directory; existing attempts must not be overwritten")
    run(args)
