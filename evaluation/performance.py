"""Paired metadata and real-loopback HTTP scheduling measurements.

The HTTP provider is deliberately simulated. These numbers measure server
scheduling under controlled blocking work, never real LLM throughput/latency.
"""
import argparse
import asyncio
import gc
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import tracemalloc

import httpx

from evaluation.benchmark import digest, distribution, manifest
from scripts.runtime_metadata import compact_rows, load_runtime_metadata

ROOT = Path(__file__).resolve().parents[1]


def recursive_bytes(value):
    seen = set()
    def walk(obj):
        if id(obj) in seen:
            return 0
        seen.add(id(obj))
        size = sys.getsizeof(obj)
        if isinstance(obj, dict):
            size += sum(walk(k)+walk(v) for k, v in obj.items())
        elif isinstance(obj, (list, tuple)):
            size += sum(walk(v) for v in obj)
        return size
    return walk(value)


def metadata_comparison():
    paths = {"baseline": ROOT / "data/chunk_metadata.json", "candidate": ROOT / "data/runtime_metadata.json"}
    loaders = {"baseline": lambda: json.loads(paths["baseline"].read_text(encoding="utf-8")),
               "candidate": lambda: load_runtime_metadata(ROOT / "data/faiss_index.bin", paths["candidate"], 785)}
    before, after = loaders["baseline"](), loaders["candidate"]()
    assert compact_rows(before) == after
    memory = {"baseline": recursive_bytes(before), "candidate": recursive_bytes(after)}
    del before, after
    samples = []
    for repeat in range(30):
        for name in (["baseline", "candidate"] if repeat%2 == 0 else ["candidate", "baseline"]):
            gc.collect()
            start = time.perf_counter()
            rows = loaders[name]()
            samples.append(dict(strategy=name, repeat=repeat, load_ms=(time.perf_counter()-start)*1000))
            del rows
    peaks = {}
    for name, loader in loaders.items():
        gc.collect()
        tracemalloc.start()
        rows = loader()
        peaks[name] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        del rows
    return dict(row_parity=True, rows=785, raw_samples=samples,
                file_bytes={k:v.stat().st_size for k,v in paths.items()},
                retained_python_object_bytes=memory, peak_python_allocated_bytes=peaks,
                load_ms={k:distribution([r["load_ms"] for r in samples if r["strategy"]==k]) for k in loaders},
                notes="30 alternating warm filesystem-cache loads each; candidate includes index SHA256 validation. "
                      "Memory is Python metadata objects/allocations, not total app RSS or native model memory. "
                      "This is metadata loading, not complete service startup.")


async def wave(client, concurrency, stream, wave_id):
    async def chat(i):
        start = time.perf_counter()
        response = await client.post("/api/chat", json=dict(message=f"controlled-{wave_id}-{i}", stream=stream))
        elapsed = (time.perf_counter()-start)*1000
        okay = response.status_code == 200
        if stream:
            events = [json.loads(line[5:].strip()) for line in response.text.splitlines() if line.startswith("data:")]
            okay = okay and bool(events) and events[-1].get("type") == "done" and not any(e.get("type")=="error" for e in events)
        return dict(kind="chat", id=i, wave=wave_id, elapsed_ms=elapsed, success=okay)
    async def health(i):
        await asyncio.sleep(0.05+0.025*i)
        start = time.perf_counter()
        response = await client.get("/api/health")
        return dict(kind="health", id=i, wave=wave_id, elapsed_ms=(time.perf_counter()-start)*1000,
                    success=response.status_code==200)
    start = time.perf_counter()
    records = await asyncio.gather(*(chat(i) for i in range(concurrency)), *(health(i) for i in range(8)))
    return dict(wave=wave_id, wall_seconds=time.perf_counter()-start, records=records)


def start_server(source):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, BENCHMARK_API_SOURCE=str(source), BENCHMARK_PROVIDER_DELAY="0.4")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "evaluation.load_fixture:app", "--host", "127.0.0.1",
                             "--port", str(port), "--log-level", "error"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic()+20
        with httpx.Client(trust_env=False, timeout=0.5) as client:
            while time.monotonic()<deadline:
                if proc.poll() is not None:
                    raise RuntimeError(proc.stderr.read().decode())
                try:
                    if client.get(url+"/api/health").status_code==200:
                        return proc,url
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
        raise RuntimeError("Fixture did not become healthy")
    except BaseException:
        proc.terminate()
        proc.wait(timeout=5)
        raise


async def http_comparison(concurrency, waves):
    samples = []
    # Counterbalance route/strategy order. Each arm receives a fresh server.
    for name, streaming in [("baseline",False),("candidate",False),("candidate",True),("baseline",True)]:
        path = ROOT / ("api/main.py" if name=="candidate" else "evaluation/baselines/pre-optimization/api_main.py")
        proc,url = start_server(path)
        try:
            async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=30,
                                        limits=httpx.Limits(max_connections=32)) as client:
                await client.post("/api/chat",json=dict(message="warmup",stream=streaming))
                runs = [await wave(client,concurrency,streaming,i) for i in range(waves)]
            records = [r for w in runs for r in w["records"]]
            samples.append(dict(strategy=name, stream=streaming, waves=runs,
                chat_ms=distribution([r["elapsed_ms"] for r in records if r["kind"]=="chat"]),
                health_ms=distribution([r["elapsed_ms"] for r in records if r["kind"]=="health"]),
                errors=sum(not r["success"] for r in records),
                chat_requests=concurrency*waves,
                effective_chat_rps=concurrency*waves/sum(w["wall_seconds"] for w in runs)))
            print(name, "stream" if streaming else "nonstream", "health p95",samples[-1]["health_ms"]["p95"],flush=True)
        finally:
            proc.terminate()
            proc.communicate(timeout=10)
    return samples


def main(args):
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=False)
    report=dict(metadata=metadata_comparison(),
                http=asyncio.run(http_comparison(args.concurrency,args.waves)),
                config=dict(concurrent_chats=args.concurrency,health_requests_per_wave=8,waves_per_arm=args.waves,
                            simulated_provider_delay_seconds=0.4,server_workers=1,network="localhost TCP",
                            llm_calls=0,real_model_inference=False),
                manifest=manifest([ROOT/p for p in ["api/main.py","scripts/runtime_metadata.py",
                    "data/runtime_metadata.json","data/chunk_metadata.json","data/faiss_index.bin",
                    "evaluation/performance.py","evaluation/load_fixture.py",
                    "evaluation/baselines/pre-optimization/api_main.py"]]))
    (output/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report['metadata'].items() if k!='raw_samples'},indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True)
    p.add_argument("--concurrency",type=int,default=8)
    p.add_argument("--waves",type=int,default=3)
    args=p.parse_args()
    if not 1 <= args.concurrency <= 16 or not 1 <= args.waves <= 20:
        p.error("Use concurrency 1-16 and waves 1-20")
    main(args)
