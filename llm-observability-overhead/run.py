#!/usr/bin/env python3
"""One run: one tool setup, one scenario, one repeat. Run with the tool's own venv (see run_full.sh).
Truth for "how many LLM calls happened" is the fake LLM's counter; stored traces are counted through each backend.

  .venv-<x>/bin/python3 run.py --tool <setup> --scenario steady|outage|pause|kill --rep N
Setups: baseline (any venv), phoenix-default, phoenix-batch, langfuse, openlit.
Scenarios (20 calls/s): steady 120 s; outage: receiving container stopped 30-90 s; pause: `docker pause` 30-90 s;
kill: the load runs in a child process that gets SIGKILL at 30 s (no flush).
Pre-registration: docs/plan-llm-observability-overhead.md (locked 2026-12-13, amendment A1)."""
import argparse, asyncio, base64, json, os, resource, signal, statistics as st, subprocess, sys, time, urllib.parse, urllib.request, uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
LLM = "http://127.0.0.1:18080"
RATE, OUT_START, OUT_END, KILL_AT = 20, 30, 90, 30
SECONDS = int(os.environ.get("HN_SECONDS", 120))  # smoke tests only; every real run uses 120
RECEIVER = {"phoenix-default": "hn-phoenix", "phoenix-batch": "hn-phoenix", "langfuse": "hnlf-langfuse-web-1", "openlit": "openlit"}


def env_file(path):
    return dict(l.strip().split("=", 1) for l in (HERE / path).read_text().splitlines() if "=" in l)


def http_json(url, method="GET", data=None, headers=None):
    req = urllib.request.Request(url, method=method, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
        return json.loads(body) if body.strip()[:1] in (b"{", b"[") else body.decode()


# ---- trace counting, one function per backend (HTTP only, no SDK) ----
def count_phoenix(run_id):
    n, cursor = 0, None
    while True:
        q = f"http://127.0.0.1:6006/v1/projects/{run_id}/spans?limit=1000" + (f"&cursor={cursor}" if cursor else "")
        try:
            d = http_json(q)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 0
            raise
        n += len(d.get("data", []))
        if not (cursor := d.get("next_cursor")):
            return n


def count_langfuse(run_id):
    """Langfuse v4 (events-only mode) serves only /api/public/v2/observations; count this run's GENERATION observations."""
    e = env_file("langfuse/.env")
    auth = base64.b64encode(f"{e['LANGFUSE_INIT_PROJECT_PUBLIC_KEY']}:{e['LANGFUSE_INIT_PROJECT_SECRET_KEY']}".encode()).decode()
    n, cursor = 0, None
    while True:
        q = f"http://127.0.0.1:13000/api/public/v2/observations?sessionId={run_id}&type=GENERATION&limit=1000" + (f"&cursor={cursor}" if cursor else "")
        d = http_json(q, headers={"Authorization": f"Basic {auth}"})
        n += len(d["data"])
        cursor = d.get("meta", {}).get("cursor")
        if not d["data"] or not cursor:
            return n


def count_openlit(run_id):
    pw = env_file("openlit/.env")["OPENLIT_DB_PASSWORD"]
    q = f"SELECT count() FROM openlit.otel_traces WHERE ServiceName = '{run_id}' AND SpanKind = 'SPAN_KIND_CLIENT' AND startsWith(SpanName, 'chat ')"  # one LLM span per call (the extra 'POST' span is the HTTP layer)
    return int(http_json(f"http://127.0.0.1:18123/?user=default&password={urllib.parse.quote(pw)}", "POST", q.encode()).strip())


LANGFUSE_RUN = []
STACK = {"phoenix-default": ["hn-phoenix"], "phoenix-batch": ["hn-phoenix"], "openlit": ["clickhouse", "nats", "openlit"],
         "langfuse": [f"hnlf-{c}-1" for c in ("langfuse-web", "langfuse-worker", "langfuse-ai-gateway", "clickhouse", "minio", "redis", "postgres")]}
UNIT = {"B": 1, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "kB": 1e3, "MB": 1e6, "GB": 1e9}


def stack_sampler(tool, stop, out):
    """Every 10 s: summed memory and CPU of the tool's backend containers (docker stats)."""
    import re, threading
    def loop():
        mem, cpu = [], []
        while not stop.is_set():
            r = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}} {{.CPUPerc}}", *STACK[tool]],
                               capture_output=True, text=True)
            m = c = 0.0
            for line in r.stdout.splitlines():
                x = re.match(r"\S+ ([\d.]+)(\w+) / \S+ ([\d.]+)%", line)
                if x:
                    m += float(x.group(1)) * UNIT.get(x.group(2), 1); c += float(x.group(3))
            if r.stdout:
                mem.append(m); cpu.append(c)
            stop.wait(10)
        out.update(stack_mem_peak_mb=round(max(mem) / 2**20) if mem else None, stack_mem_median_mb=round(st.median(mem) / 2**20) if mem else None,
                   stack_cpu_pct_median=round(st.median(cpu), 1) if cpu else None, stack_samples=len(mem))
    t = threading.Thread(target=loop, daemon=True); t.start(); return t
COUNT = {"phoenix-default": count_phoenix, "phoenix-batch": count_phoenix, "langfuse": count_langfuse, "openlit": count_openlit}


def stable_count(tool, run_id, settle=15, cap=240):
    """Poll until the count has not changed for `settle` seconds (ingestion is asynchronous in every backend)."""
    last, since, t0 = -1, time.time(), time.time()
    while time.time() - t0 < cap:
        n = COUNT[tool](run_id)
        if n != last:
            last, since = n, time.time()
        elif time.time() - since >= settle:
            return n, round(time.time() - t0, 1)
        time.sleep(3)
    return last, round(time.time() - t0, 1)


# ---- instrumentation: each tool's documented Python setup ----
def instrument(tool, run_id):
    """Returns (client, kwargs added to each call, flush function)."""
    if tool in ("phoenix-default", "phoenix-batch"):
        from phoenix.otel import register
        from openinference.instrumentation.openai import OpenAIInstrumentor
        tp = register(project_name=run_id, endpoint="http://127.0.0.1:6006/v1/traces", batch=tool == "phoenix-batch", verbose=False)
        OpenAIInstrumentor().instrument(tracer_provider=tp)
        from openai import AsyncOpenAI
        return AsyncOpenAI(base_url=f"{LLM}/v1", api_key="fake", max_retries=0), {}, lambda: (tp.force_flush(60_000), tp.shutdown())
    if tool == "langfuse":
        e = env_file("langfuse/.env")
        os.environ.update(LANGFUSE_PUBLIC_KEY=e["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"], LANGFUSE_SECRET_KEY=e["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
                          LANGFUSE_BASE_URL="http://127.0.0.1:13000")
        from langfuse import get_client
        from langfuse.openai import AsyncOpenAI
        lf = get_client()
        LANGFUSE_RUN.append(run_id)  # load() wraps the calls in propagate_attributes(session_id=run_id), the v5 way
        return AsyncOpenAI(base_url=f"{LLM}/v1", api_key="fake", max_retries=0), {}, lambda: (lf.flush(), lf.shutdown())
    if tool == "openlit":
        import openlit
        from opentelemetry import trace
        openlit.init(otlp_endpoint="http://127.0.0.1:14318", application_name=run_id)
        from openai import AsyncOpenAI
        tp = trace.get_tracer_provider()
        return AsyncOpenAI(base_url=f"{LLM}/v1", api_key="fake", max_retries=0), {}, lambda: (tp.force_flush(60_000), tp.shutdown())
    from openai import AsyncOpenAI
    return AsyncOpenAI(base_url=f"{LLM}/v1", api_key="fake", max_retries=0), {}, lambda: None


def side_effect(tool, scenario, log, t0):
    """Stop/pause the receiving container at 30 s and bring it back at 90 s of wall-clock time. Runs in its own thread:
    a synchronous exporter can block the app's event loop, and the schedule must not depend on that loop."""
    import threading
    if scenario not in ("outage", "pause") or tool not in RECEIVER:
        return None
    c = RECEIVER[tool]
    down, up = (["docker", "stop", "-t", "0", c], ["docker", "start", c]) if scenario == "outage" else (["docker", "pause", c], ["docker", "unpause", c])
    def run():
        time.sleep(max(0, t0 + OUT_START - time.perf_counter()))
        log["down_rc"] = subprocess.run(down, capture_output=True).returncode
        log["down_at_s"] = round(time.perf_counter() - t0, 2)
        time.sleep(max(0, t0 + OUT_END - time.perf_counter()))
        log["up_rc"] = subprocess.run(up, capture_output=True).returncode
        log["up_at_s"] = round(time.perf_counter() - t0, 2)
    th = threading.Thread(target=run, daemon=True); th.start(); return th


async def load(tool, scenario, run_id, rows_path=None):
    client, extra, flush = instrument(tool, run_id)
    import contextlib
    with (__import__("langfuse").propagate_attributes(session_id=run_id) if LANGFUSE_RUN else contextlib.nullcontext()):
        await client.chat.completions.create(model="fake", messages=[{"role": "user", "content": "warm-up"}], **extra)  # traced, not counted
    http_json(f"{LLM}/reset", "POST")
    rows, log = [], {}

    async def one(i):
        t = time.perf_counter()
        try:
            await client.chat.completions.create(model="fake", messages=[{"role": "user", "content": f"request {i}"}], **extra)
            ok = True
        except Exception as e:  # noqa: BLE001 - recorded, never retried
            ok = f"{type(e).__name__}: {e}"[:120]
        rows.append({"i": i, "t": round(t - t0, 4), "ms": round((time.perf_counter() - t) * 1000, 3), "ok": ok})
        if rows_path:  # kill scenario: the parent reads this after SIGKILL
            with open(rows_path, "a") as f:
                f.write(json.dumps(rows[-1]) + "\n")

    import contextlib
    ctx = contextlib.nullcontext()
    if LANGFUSE_RUN:
        from langfuse import propagate_attributes
        ctx = propagate_attributes(session_id=LANGFUSE_RUN[0])
    ctx.__enter__()  # tasks created below copy this context
    cpu0 = resource.getrusage(resource.RUSAGE_SELF)
    t0 = time.perf_counter()
    side = side_effect(tool, scenario, log, t0)
    tasks = []
    for i in range(SECONDS * RATE):
        await asyncio.sleep(max(0, t0 + i / RATE - time.perf_counter()))
        tasks.append(asyncio.create_task(one(i)))
    await asyncio.gather(*tasks)
    if side:
        await asyncio.to_thread(side.join)
    wall = time.perf_counter() - t0
    cpu1 = resource.getrusage(resource.RUSAGE_SELF)
    flush_t = time.perf_counter()
    await asyncio.to_thread(flush)
    log["flush_s"] = round(time.perf_counter() - flush_t, 2)
    log["wall_s"] = round(wall, 2)
    log["cpu_ms_per_call"] = round(1000 * ((cpu1.ru_utime + cpu1.ru_stime) - (cpu0.ru_utime + cpu0.ru_stime)) / len(rows), 3)
    return rows, log


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * q))], 2) if xs else None


def versions():
    import importlib.metadata as m
    v = {"python": sys.version.split()[0]}
    for p in ("openai", "opentelemetry-sdk", "arize-phoenix-otel", "openinference-instrumentation-openai", "langfuse", "openlit"):
        try:
            v[p] = m.version(p)
        except m.PackageNotFoundError:
            pass
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tool", choices=["baseline", *COUNT], required=True)
    ap.add_argument("--scenario", choices=["steady", "outage", "pause", "kill"], required=True)
    ap.add_argument("--rep", type=int, required=True)
    ap.add_argument("--child", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.child:  # kill scenario child: run the load, the parent kills it
        asyncio.run(load(a.tool, "steady", a.child, rows_path=HERE / "results" / f"{a.child}.rows"))
        return
    run_id = f"{a.tool}-{a.scenario}-r{a.rep}-{uuid.uuid4().hex[:6]}"
    venv = Path(sys.executable).parent.parent.name
    if a.scenario == "kill":
        http_json(f"{LLM}/reset", "POST")
        p = subprocess.Popen([sys.executable, __file__, "--tool", a.tool, "--scenario", "steady", "--rep", str(a.rep), "--child", run_id])
        rows_file = HERE / "results" / f"{run_id}.rows"
        while not rows_file.exists() and p.poll() is None:  # first call done: load has started
            time.sleep(0.05)
        time.sleep(KILL_AT)
        p.send_signal(signal.SIGKILL); p.wait()
        rows = [json.loads(l) for l in rows_file.read_text().splitlines()] if rows_file.exists() else []
        log = {"killed_after_s": KILL_AT}
    else:
        import threading
        stop, stack = threading.Event(), {}
        sampler = stack_sampler(a.tool, stop, stack) if a.tool in STACK and a.scenario == "steady" else None
        rows, log = asyncio.run(load(a.tool, a.scenario, run_id))
        if sampler:
            stop.set(); sampler.join(); log.update(stack)
    served = http_json(f"{LLM}/stats")["served"]
    stored, settle_s = stable_count(a.tool, run_id) if a.tool in COUNT else (None, None)
    ok = [r["ms"] for r in rows if r["ok"] is True]
    win = [r["ms"] for r in rows if OUT_START <= r["t"] < OUT_END and r["ok"] is True]
    out = {"tool": a.tool, "scenario": a.scenario, "rep": a.rep, "run_id": run_id, "venv": venv, "versions": versions(),
           "calls": len(rows), "errors": sum(r["ok"] is not True for r in rows), "served": served,
           "stored": stored, "expected": served + 1 if stored is not None else None,  # +1: the traced warm-up call
           "lost": served + 1 - stored if stored is not None else None, "count_settle_s": settle_s,
           "p50_ms": pct(ok, .5), "p99_ms": pct(ok, .99), "max_ms": pct(ok, 1.0),
           "window_30_90_p50_ms": pct(win, .5), "window_30_90_p99_ms": pct(win, .99), "window_30_90_calls_ok": len(win),
           **log, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    print(json.dumps(out), flush=True)
    with (HERE / "results" / "runs.jsonl").open("a") as f:
        f.write(json.dumps(out) + "\n")
    with (HERE / "results" / "rows" / f"{run_id}.json").open("w") as f:
        json.dump(rows, f)


if __name__ == "__main__":
    (HERE / "results" / "rows").mkdir(parents=True, exist_ok=True)
    main()
