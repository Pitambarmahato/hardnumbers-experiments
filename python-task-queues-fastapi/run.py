#!/usr/bin/env python3
"""Runner for the Python task queue experiment (plan: docs/plan-python-task-queues-fastapi.md).
  python3 run.py selftest     wiring check, no timing claims
  python3 run.py calibrate    CPU_ITERS for a ~20 ms cpu job inside the worker container
  python3 run.py probe        Session 1 feasibility probe (results/probe.jsonl)
  python3 run.py matrix       full run, resumable (results/runs.jsonl)
Every row records versions, config, round, order, swap before/after. Nothing here deletes data outside Redis."""
import datetime, json, os, random, re, subprocess as sp, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"; (RES / "k6").mkdir(parents=True, exist_ok=True)
LIBS = ["celery", "dramatiq", "taskiq", "arq", "rq"]
BROKER = "redis://redis:6379/0"
WCMD = {  # (lib, config) -> worker command. default = documented CLI, no tuning flags
    ("celery", "default"): "exec celery -A jobs_celery worker --loglevel=WARNING",
    ("celery", "io_matched"): "exec celery -A jobs_celery worker --loglevel=WARNING -P threads -c 100",
    ("celery", "cpu_matched"): "exec celery -A jobs_celery worker --loglevel=WARNING -c 2",
    ("dramatiq", "default"): "exec dramatiq jobs_dramatiq",
    ("dramatiq", "io_matched"): "exec dramatiq jobs_dramatiq --processes 2 --threads 50",
    ("dramatiq", "cpu_matched"): "exec dramatiq jobs_dramatiq --processes 2 --threads 1",
    ("taskiq", "default"): "exec taskiq worker jobs_taskiq:broker",
    ("taskiq", "io_matched"): "exec taskiq worker jobs_taskiq:broker --workers 2 --max-async-tasks 50",
    ("taskiq", "cpu_matched"): "exec taskiq worker jobs_taskiq:broker --workers 2 --max-async-tasks 1",
    ("arq", "default"): "exec arq jobs_arq.WorkerSettings",
    ("arq", "io_matched"): "exec arq jobs_arq.WorkerSettings",          # + ARQ_MAX_JOBS=100
    ("arq", "cpu_matched"): "exec arq jobs_arq.WorkerSettings",         # arq has one process only
    ("rq", "default"): f"exec rq worker --url {BROKER} --quiet",
    ("rq", "io_matched"): f"rq worker --url {BROKER} --quiet & rq worker --url {BROKER} --quiet & wait",
    ("rq", "cpu_matched"): f"rq worker --url {BROKER} --quiet & rq worker --url {BROKER} --quiet & wait",
}
CPU_ITERS = os.environ.get("CPU_ITERS")


def sh(cmd, check=True):
    p = sp.run(cmd, capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(cmd)} -> {p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p.stdout


def dc(*a, check=True): return sh(["docker", "compose", "--profile", "worker", "--profile", "k6", *a], check)
def rcli(c, *a): return sh(["docker", "exec", c, "redis-cli", *a]).strip()
def hgetall(key):
    lines = rcli("hnq-ledger", "HGETALL", key).splitlines()
    return dict(zip(lines[::2], lines[1::2]))
def flush(): rcli("hnq-redis", "FLUSHALL"); rcli("hnq-ledger", "FLUSHALL")
def api_of(lib): return "hnq-api-arq" if lib == "arq" else "hnq-api"


def machine():
    sw = sh(["sysctl", "-n", "vm.swapusage"])
    used = float(re.search(r"used = ([\d.]+)M", sw).group(1))
    ac = "AC Power" in sh(["pmset", "-g", "batt"])
    return {"swap_used_mb": used, "on_ac": ac}


def guard():
    m = machine()
    if not m["on_ac"]:
        sys.exit("STOP: Mac is on battery (stop rule). Plug in and re-run; the runner resumes.")
    return m


VERS = None
def versions():
    global VERS
    if VERS is None:
        code = "import importlib.metadata as m,json;print(json.dumps({p:m.version(p) for p in %r if __import__('importlib.util').util.find_spec(p.replace('-','_'))}))"
        a = json.loads(sh(["docker", "run", "--rm", "hnq-app", "python", "-c", code % ["celery", "kombu", "dramatiq", "taskiq", "taskiq-redis", "rq", "redis", "fastapi", "uvicorn"]]))
        b = json.loads(sh(["docker", "run", "--rm", "hnq-arq", "python", "-c", code % ["arq", "redis", "hiredis", "fastapi", "uvicorn"]]))
        b = {("redis(arq image)" if k == "redis" else k): v for k, v in b.items()}
        rv = rcli("hnq-redis", "INFO", "server")
        VERS = {**a, **b, "redis-server": re.search(r"redis_version:(\S+)", rv).group(1),
                "k6": sh(["docker", "run", "--rm", "grafana/k6:latest", "version"]).split()[1]}
    return VERS


def up():
    dc("up", "-d", "redis", "ledger", "api", "api-arq")
    for c in ("hnq-api", "hnq-api-arq"):
        for _ in range(60):
            ok = sp.run(["docker", "exec", c, "python", "-c", "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"], capture_output=True).returncode == 0
            if ok:
                break
            time.sleep(1)
        else:
            sys.exit(f"{c} did not become healthy")


def start_worker(lib, conf, qconf):
    sh(["docker", "rm", "-f", "hnq-worker"], check=False)
    env = ["-e", f"QCONF={qconf}"] + (["-e", f"CPU_ITERS={CPU_ITERS}"] if CPU_ITERS else [])
    if lib == "arq" and conf == "io_matched":
        env += ["-e", "ARQ_MAX_JOBS=100"]
    dc("run", "-d", "--name", "hnq-worker", *env, "worker-arq" if lib == "arq" else "worker", "sh", "-c", WCMD[(lib, conf)])


def procs():
    out = sh(["docker", "top", "hnq-worker", "-eo", "pid,nlwp,comm"], check=False).splitlines()[1:]
    rows = [l.split() for l in out if l.strip()]
    return {"processes": len(rows), "threads": sum(int(r[1]) for r in rows if r[1].isdigit()), "comm": sorted({r[2] for r in rows if len(r) > 2})}


def enqueue(lib, job, n, qconf):
    env = ["-e", f"QCONF={qconf}"] + (["-e", f"CPU_ITERS={CPU_ITERS}"] if CPU_ITERS else [])
    return json.loads(sh(["docker", "exec", *env, api_of(lib), "python", "enqueue.py", lib, job, str(n)]).strip().splitlines()[-1])


def throughput(lib, job, conf, n, timeout=900):
    flush()
    enq = enqueue(lib, job, n, "default")
    t0 = time.time(); start_worker(lib, conf, "default")
    time.sleep(2); pr = procs()
    while int(rcli("hnq-ledger", "HLEN", "runs")) < n and time.time() - t0 < timeout:
        time.sleep(0.5)
    time.sleep(1)  # let any duplicate show up
    runs, at = hgetall("runs"), [float(v) for v in hgetall("runs_at").values()]
    sh(["docker", "rm", "-f", "hnq-worker"], check=False)
    done = len(runs)
    at.sort()
    first, last = (at[0], at[-1]) if at else (0, 0)
    k = max(1, int(0.99 * n))  # A2: rate over the first 99% of completions; the tail is reported separately
    t99 = at[k - 1] if done >= k else None
    return {"test": "throughput", "lib": lib, "job": job, "config": conf, "n": n, "completed": done,
            "duplicates": sum(1 for v in runs.values() if int(v) > 1), "timed_out": done < n,
            "jobs_per_s_p99": round(k / (t99 - first), 2) if t99 and t99 > first else None,
            "jobs_per_s": round(n / (last - first), 2) if done == n and last > first else None,
            "tail_after_p99_s": round(last - t99, 3) if t99 and done == n else None,
            "start_to_first_s": round(first - t0, 3) if at else None, "drain_s": round(last - first, 3),
            "enqueue_s": enq["enqueue_s"], **pr}


def crash(lib, qconf, n=100, kill_after=1.0, gap=2.0, window=120.0, extend=None):
    flush()
    enqueue(lib, "long", n, qconf)
    t0 = time.time(); start_worker(lib, "default", qconf)
    while int(rcli("hnq-ledger", "HLEN", "starts")) < 1 and time.time() - t0 < 60:  # A2: kill relative to the first job start
        time.sleep(0.1)
    first_start = round(time.time() - t0, 2)
    time.sleep(kill_after); pr = procs()
    sh(["docker", "kill", "-s", "KILL", "hnq-worker"]); t_kill = time.time()
    starts, runs = hgetall("starts"), hgetall("runs")
    in_flight = sorted(set(starts) - set(runs))
    done_before = len(runs)
    time.sleep(gap); sh(["docker", "start", "hnq-worker"]); t_restart = time.time()
    back = {}
    while time.time() - t_restart < window:
        time.sleep(2)
        runs_at = hgetall("runs_at")
        for j in in_flight:
            if j not in back and j in runs_at:
                back[j] = round(float(runs_at[j]) - t_restart, 2)
        if len(back) == len(in_flight) and int(rcli("hnq-ledger", "HLEN", "runs")) >= n:
            break
    starts, runs = hgetall("starts"), hgetall("runs")
    back_scored = dict(back)
    ext = {}
    if extend:  # A2: keep watching (round 1 only) to tell "late" from "never"; not used to score H1/H2
        while time.time() - t_restart < extend:
            time.sleep(5)
            runs_at = hgetall("runs_at")
            for j in in_flight:
                if j not in back and j in runs_at:
                    back[j] = round(float(runs_at[j]) - t_restart, 2)
            if len(back) == len(in_flight) and int(rcli("hnq-ledger", "HLEN", "runs")) >= n:
                break
        r2 = hgetall("runs")
        ext = {"extended_to_s": extend, "back_by_extended": len(back), "lost_by_extended": len([j for j in in_flight if j not in r2]),
               "last_back_extended_s": max(back.values()) if back else None, "completed_total_extended": len(r2),
               "ran_twice_extended": sum(1 for v in r2.values() if int(v) > 1)}
    sh(["docker", "rm", "-f", "hnq-worker"], check=False)
    back = back_scored
    tag = f"{lib}_{qconf}_{int(t_kill)}"
    (RES / "ledgers").mkdir(exist_ok=True)
    (RES / "ledgers" / f"{tag}.json").write_text(json.dumps({"starts": starts, "runs": runs, "in_flight": in_flight, "back": back}))
    lost = [j for j in in_flight if j not in runs]
    return {"test": "crash", "lib": lib, "config": qconf, "n": n, "first_start_s": first_start, "kill_after_first_start_s": kill_after, "done_before_kill": done_before,
            "in_flight_at_kill": len(in_flight), "back_in_window": len(back), "lost_in_window": len(lost),
            "lost_pct": round(100 * len(lost) / len(in_flight), 1) if in_flight else None,
            "last_back_s": max(back.values()) if back else None,
            "never_started_not_done": sum(1 for i in range(n) if f"long-{i:06d}" not in starts and f"long-{i:06d}" not in runs),
            "completed_total": len(runs), "ran_twice": sum(1 for v in runs.values() if int(v) > 1),
            "started_twice": sum(1 for v in starts.values() if int(v) > 1), "window_s": window, "ledger": f"ledgers/{tag}.json", **ext, **pr}


def api(lib, rate, bg=None):
    flush()
    if bg is None:
        target, health, name = f"http://{'api-arq' if lib == 'arq' else 'api'}:8000/enqueue/{lib}?job=io", "", f"api_{lib}_{rate}_{int(time.time())}"
    elif bg == "none":  # baseline: /health alone at 20 req/s
        target, health, name = "http://api:8000/health", "http://api:8000/health", f"bg_none_0_{int(time.time())}"
    else:
        target, health, name = f"http://api:8000/bg/{bg}", "http://api:8000/health", f"bg_{bg}_{rate}_{int(time.time())}"
    dc("run", "--rm", "-e", f"TARGET={target}", "-e", f"RATE={rate}", "-e", f"HEALTH={health}", "-e", f"NAME={name}",
       "k6", "run", "--quiet", "/scripts/load.js")
    m = json.loads((RES / "k6" / f"{name}.json").read_text())
    g = lambda k: m.get(k, {}).get("values", {})
    d, h = g("http_req_duration{scenario:measure}"), g("http_req_duration{scenario:health}")
    row = {"test": "api" if bg is None else "bg", "lib": lib if bg is None else "BackgroundTasks", "job": bg or "io", "rate": rate,
           "p50_ms": d.get("med"), "p99_ms": d.get("p(99)"), "max_ms": d.get("max"), "requests": d.get("count"),
           "failed_rate": g("http_req_failed{scenario:measure}").get("rate"), "dropped": g("dropped_iterations").get("count", 0),
           "health_p50_ms": h.get("med"), "health_p99_ms": h.get("p(99)"), "k6_summary": f"k6/{name}.json"}
    if bg:
        time.sleep(3); row["bg_jobs_done"] = int(rcli("hnq-ledger", "HLEN", "runs"))
    return row


def record(path, row, rnd, order):
    row = {**row, "round": rnd, "order": order, "ts": datetime.datetime.now().isoformat(timespec="seconds"), "versions": versions(),
           "limits": {"worker": "2 CPU / 1 GB", "api": "1 CPU / 1 GB", "redis": "1 CPU / 1 GB", "ledger": "0.5 CPU"}, "cpu_iters": CPU_ITERS}
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps({k: v for k, v in row.items() if k not in ("versions", "limits")}))


def run_cells(cells, path):
    done = set()
    if path.exists():
        done = {json.loads(l)["cell"] for l in path.read_text().splitlines() if l.strip()}
    for order, (cell, fn) in enumerate(cells):
        if cell in done:
            continue
        m0 = guard()
        row = fn()
        m1 = machine()
        row.update(cell=cell, swap_before_mb=m0["swap_used_mb"], swap_after_mb=m1["swap_used_mb"])
        if row.get("test") == "crash" and row["completed_total"] + row["lost_in_window"] + row["never_started_not_done"] < row["n"] - row["in_flight_at_kill"]:
            sys.exit(f"STOP: ledger does not add up in {cell}: {row}")
        record(path, row, cell.split("|")[-1], order)
        if m1["swap_used_mb"] - m0["swap_used_mb"] > 1024:
            sys.exit(f"STOP: swap grew > 1 GB during {cell}")


def selftest():
    up(); print("versions", versions())
    for lib in LIBS:
        r = throughput(lib, "io", "default", 20, timeout=60)
        assert r["completed"] == 20 and r["duplicates"] == 0, r
        print("OK throughput wiring", lib, r["processes"], "procs", r["threads"], "threads")
    flush()
    for lib in LIBS:
        c = "hnq-api-arq" if lib == "arq" else "hnq-api"
        sh(["docker", "exec", c, "python", "-c", f"import urllib.request as u;u.urlopen(u.Request('http://localhost:8000/enqueue/{lib}?job=io',method='POST'))"])
    print("OK api enqueue endpoints")
    r = crash("celery", "default", n=10, kill_after=3, gap=1, window=6)
    print("OK crash plumbing", {k: r[k] for k in ("in_flight_at_kill", "lost_in_window", "completed_total")})
    print("SELFTEST PASS")


def calibrate():
    code = ("import time,common as c\nfor it in (100000,200000,300000,400000):\n c.CPU_ITERS=it;c.cpu_work();ts=[]\n"
            " for _ in range(15):\n  t=time.perf_counter();c.cpu_work();ts.append(time.perf_counter()-t)\n"
            " ts.sort();print(it,round(ts[7]*1000,2),'ms median')")
    print(sh(["docker", "compose", "--profile", "worker", "run", "--rm", "worker", "python", "-c", code]))


def probe():
    up(); cells = []
    for r in (1, 2):
        cells += [(f"crash|celery|default|p{r}", lambda: crash("celery", "default")),
                  (f"crash|celery|safe|p{r}", lambda: crash("celery", "safe")),
                  (f"crash|taskiq|default|p{r}", lambda: crash("taskiq", "default")),
                  (f"tp|celery|io|default|p{r}", lambda: throughput("celery", "io", "default", 10000)),
                  (f"tp|taskiq|io|default|p{r}", lambda: throughput("taskiq", "io", "default", 10000)),
                  (f"api|celery|500|p{r}", lambda: api("celery", 500)),
                  (f"api|taskiq|500|p{r}", lambda: api("taskiq", 500))]
    run_cells(cells, RES / "probe.jsonl")


def probe2():
    """A2 harness check: event-triggered kill puts jobs in flight for every library; sizes the slow throughput cells."""
    up(); cells = []
    for lib in LIBS:
        cells.append((f"crash|{lib}|default|q1", lambda lib=lib: crash(lib, "default")))
    for lib in ("rq", "arq", "dramatiq"):
        cells.append((f"tp|{lib}|io|default|q1", lambda lib=lib: throughput(lib, "io", "default", 1000)))
        cells.append((f"tp|{lib}|cpu|default|q1", lambda lib=lib: throughput(lib, "cpu", "default", 400)))
    run_cells(cells, RES / "probe2.jsonl")


def matrix():
    """Full run (plan + A1 + A2): 3 rounds, cell order shuffled per round (seeded), resumable."""
    up()
    for rnd in (1, 2, 3):
        cells = []
        for lib in LIBS:
            for job, nn in (("io", 2000), ("cpu", 600)):
                for conf in ("default", f"{job}_matched"):
                    cells.append((f"tp|{lib}|{job}|{conf}|r{rnd}", lambda lib=lib, job=job, conf=conf, nn=nn: throughput(lib, job, conf, nn)))
        for lib, q in (("celery", "default"), ("celery", "safe"), ("celery", "safe_vt60"), ("rq", "default"), ("rq", "safe"),
                       ("dramatiq", "default"), ("arq", "default"), ("taskiq", "default"), ("taskiq", "list")):
            cells.append((f"crash|{lib}|{q}|r{rnd}", lambda lib=lib, q=q, rnd=rnd: crash(lib, q, extend=660.0 if rnd == 1 else None)))
        for lib in LIBS:
            for rate in (100, 500):
                cells.append((f"api|{lib}|{rate}|r{rnd}", lambda lib=lib, rate=rate: api(lib, rate)))
        for bg in ("none", "io", "cpu"):
            cells.append((f"bg|{bg}|r{rnd}", lambda bg=bg: api(None, 50, bg=bg)))
        random.Random(rnd).shuffle(cells)
        run_cells(cells, RES / "runs.jsonl")


if __name__ == "__main__":
    {"selftest": selftest, "calibrate": calibrate, "probe": probe, "probe2": probe2, "matrix": matrix}[sys.argv[1]]()
