#!/usr/bin/env python3
"""Session 1 probe: baseline vs Phoenix (documented quickstart setup) at a fixed call rate, optional backend outage.
Truth for "how many calls happened" is the fake LLM's own counter; traces are counted through Phoenix's REST API.
  .venv/bin/python3 probe.py --tool baseline|phoenix [--seconds 60] [--rate 20] [--outage 20,80] [--batch]"""
import argparse, asyncio, json, resource, statistics as st, subprocess, time, urllib.request, uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
LLM = "http://127.0.0.1:18080"
PHOENIX = "http://127.0.0.1:6006"
CONTAINER = "hn-phoenix"


def get(url, method="GET"):
    with urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=30) as r:
        return json.loads(r.read())


def count_phoenix_spans(project):
    n, cursor = 0, None
    while True:
        q = f"{PHOENIX}/v1/projects/{project}/spans?limit=1000" + (f"&cursor={cursor}" if cursor else "")
        try:
            d = get(q)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 0
            raise
        n += len(d.get("data", []))
        cursor = d.get("next_cursor")
        if not cursor:
            return n


async def outage(start, end, log):
    await asyncio.sleep(start)
    log["outage_stop"] = time.perf_counter()
    await asyncio.to_thread(subprocess.run, ["docker", "stop", "-t", "0", CONTAINER], capture_output=True)
    await asyncio.sleep(end - start)
    await asyncio.to_thread(subprocess.run, ["docker", "start", CONTAINER], capture_output=True)
    log["outage_start_again"] = time.perf_counter()


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tool", choices=["baseline", "phoenix"], required=True)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--rate", type=int, default=20)
    ap.add_argument("--outage")
    ap.add_argument("--batch", action="store_true", help="BatchSpanProcessor instead of the quickstart default")
    a = ap.parse_args()
    project = f"probe-{uuid.uuid4().hex[:8]}"
    tp = None
    if a.tool == "phoenix":  # documented quickstart: register(...) then the OpenAI instrumentor
        from phoenix.otel import register
        from openinference.instrumentation.openai import OpenAIInstrumentor
        tp = register(project_name=project, endpoint=f"{PHOENIX}/v1/traces", batch=a.batch, verbose=False)
        OpenAIInstrumentor().instrument(tracer_provider=tp)
    from openai import AsyncOpenAI
    client = AsyncOpenAI(base_url=f"{LLM}/v1", api_key="fake", max_retries=0)
    get(f"{LLM}/reset", "POST")
    await client.chat.completions.create(model="fake", messages=[{"role": "user", "content": "warm-up"}])  # not counted
    get(f"{LLM}/reset", "POST")

    rows, log = [], {}
    async def one(i):
        t = time.perf_counter()
        try:
            await client.chat.completions.create(model="fake", messages=[{"role": "user", "content": f"request {i}"}])
            ok = True
        except Exception as e:  # noqa: BLE001 - record, do not retry
            ok = str(e)[:120]
        rows.append({"i": i, "t": t - t0, "ms": (time.perf_counter() - t) * 1000, "ok": ok})

    cpu0 = resource.getrusage(resource.RUSAGE_SELF)
    t0 = time.perf_counter()
    side = asyncio.create_task(outage(*map(int, a.outage.split(",")), log)) if a.outage else None
    tasks = []
    for i in range(a.seconds * a.rate):
        await asyncio.sleep(max(0, t0 + i / a.rate - time.perf_counter()))
        tasks.append(asyncio.create_task(one(i)))
    await asyncio.gather(*tasks)
    if side:
        await side
    cpu1 = resource.getrusage(resource.RUSAGE_SELF)
    if tp:
        flushed = tp.force_flush(timeout_millis=60_000)
        tp.shutdown()
        await asyncio.sleep(5)
    served = get(f"{LLM}/stats")["served"]
    spans = count_phoenix_spans(project) if tp else None
    lat = sorted(r["ms"] for r in rows if r["ok"] is True)
    out = {"tool": a.tool, "batch": a.batch, "project": project, "seconds": a.seconds, "rate": a.rate, "outage": a.outage,
           "calls": len(rows), "errors": sum(r["ok"] is not True for r in rows), "served": served, "spans": spans,
           "lost": (served + 1 - spans) if spans is not None else None,  # +1: the warm-up call is traced but not counted in served
           "p50_ms": round(st.median(lat), 2), "p99_ms": round(lat[int(len(lat) * 0.99)], 2),
           "cpu_ms_per_call": round(1000 * ((cpu1.ru_utime + cpu1.ru_stime) - (cpu0.ru_utime + cpu0.ru_stime)) / len(rows), 3),
           "flushed": flushed if tp else None, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if a.outage:  # latency of calls made during the outage window
        s, e = map(int, a.outage.split(","))
        win = sorted(r["ms"] for r in rows if s <= r["t"] < e and r["ok"] is True)
        out["outage_p99_ms"] = round(win[int(len(win) * 0.99)], 2) if win else None
    print(json.dumps(out))
    with (HERE / "results" / "probe.jsonl").open("a") as f:
        f.write(json.dumps({**out, "rows": rows}) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
