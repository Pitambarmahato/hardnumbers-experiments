#!/usr/bin/env python3
"""FastAPI under four ASGI servers: capacity ladder, SIGTERM drain, rolling restart behind nginx, memory.
Usage: python3 run.py selftest | probe | matrix
Rows go to results/<cmd>.jsonl; raw k6 output to results/k6/ and results/deploy/."""
import json
import random
import re
import subprocess as sp
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
RES = HERE / "results"
(RES / "k6").mkdir(parents=True, exist_ok=True)
(RES / "deploy").mkdir(exist_ok=True)

# Documented CLI, 2 workers each, nothing else tuned.
SERVERS = {
    "uvicorn": "uvicorn main:app --host 0.0.0.0 --port 8000 --workers 2",
    "gunicorn": "gunicorn main:app -k uvicorn_worker.UvicornWorker -w 2 -b 0.0.0.0:8000",
    "granian": "granian --interface asgi --host 0.0.0.0 --port 8000 --workers 2 main:app",
    "hypercorn": "hypercorn main:app -b 0.0.0.0:8000 -w 2",
}
STEPS = {"json": [4000, 8000] + list(range(10000, 32001, 2000)),  # A2/A3: probe passed 8,000; 2,000 steps above it
         "io": list(range(2000, 16001, 2000))}  # A3: /io limits sat between 4,000 and 12,000, so 2,000 steps
P99_LIMIT_MS = 100
# A5 follow-up (not pre-registered): Granian variants for the /io diagnosis
FOLLOWUP = {"granian_bp4096": SERVERS["granian"] + " --backpressure 4096",
            "granian_asyncio": SERVERS["granian"] + " --loop asyncio"}


def sh(cmd, check=True, env=None, timeout=None):
    r = sp.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def dc(*a, server=None, check=True, timeout=None):
    import os
    env = dict(os.environ, SERVER_CMD={**SERVERS, **FOLLOWUP}[server]) if server else None
    return sh(["docker", "compose", "--profile", "k6", "--profile", "rolling", *a], check, env, timeout)


def guard():
    if "AC Power" not in sh(["pmset", "-g", "batt"]):
        sys.exit("STOP: on battery (plan stop rule)")
    return swap_mb()


def swap_mb():
    m = re.search(r"used = ([\d.]+)M", sh(["sysctl", "vm.swapusage"]))
    return float(m.group(1)) if m else -1.0


def healthy(container, port=8000, tries=60):
    code = f"import urllib.request;urllib.request.urlopen('http://localhost:{port}/health',timeout=2)"
    for _ in range(tries):
        if sp.run(["docker", "exec", container, "python", "-c", code], capture_output=True).returncode == 0:
            return True
        time.sleep(0.5)
    return False


def start(server, services=("app",)):
    dc("rm", "-sf", "app", "app1", "app2", "nginx", check=False)
    dc("up", "-d", *services, server=server)
    for c in [s.replace("app", "hna-app") for s in services if s.startswith("app")]:
        if not healthy(c):
            raise RuntimeError(f"{c} not healthy ({server})")


def stop_all():
    dc("rm", "-sf", "app", "app1", "app2", "nginx", check=False)


def procs(container):
    out = sh(["docker", "top", container, "-eo", "pid,nlwp,comm"], check=False).splitlines()[1:]
    rows = [l.split() for l in out if l.strip()]
    return {"processes": len(rows), "threads": sum(int(r[1]) for r in rows if r[1].isdigit())}


def mem_mb(container):
    s = sh(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container]).split("/")[0].strip()
    num = float(re.match(r"[\d.]+", s).group())
    return round(num * (1024 if s.endswith("GiB") else 1 if s.endswith("MiB") else 1 / 1024), 1)


def versions():
    code = ("import importlib.metadata as m,json;print(json.dumps({p:m.version(p) for p in "
            "['fastapi','starlette','uvicorn','gunicorn','uvicorn-worker','granian','hypercorn','uvloop','httptools','pydantic']}))")
    v = json.loads(sh(["docker", "run", "--rm", "hna-app", "python", "-c", code]))
    v["python"] = sh(["docker", "run", "--rm", "hna-app", "python", "-c", "import sys;print(sys.version.split()[0])"]).strip()
    v["k6"] = sh(["docker", "run", "--rm", "grafana/k6:latest", "version"]).split()[1]
    v["nginx"] = sp.run(["docker", "run", "--rm", "--entrypoint", "nginx", "nginx:1.29-alpine", "-v"],
                        capture_output=True, text=True).stderr.strip().split("/")[-1]
    return v


# ---------- tests ----------

def cpu_sampler():
    """Sample docker stats every 3 s in a thread; returns (stop_fn) that yields {container: max CPU%}."""
    import threading
    out, flag = {}, {"stop": False}

    def loop():
        while not flag["stop"]:
            o = sh(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}"], check=False)
            for line in o.splitlines():
                if line.strip():
                    n, c = line.split()
                    n = "k6" if "-k6-" in n else n
                    out.setdefault(n, []).append(float(c.rstrip("%")))
            time.sleep(3)
    th = threading.Thread(target=loop, daemon=True)
    th.start()

    def stop():
        flag["stop"] = True
        th.join()
        return {k: max(v) for k, v in out.items()}
    return stop


def step(server, ep, rate, vus=None):
    name = f"cap_{server}_{ep}_{rate}_{int(time.time())}"
    stop_cpu = cpu_sampler()
    dc("run", "--rm", "-e", f"TARGET=http://app:8000/{ep}", "-e", f"RATE={rate}", "-e", f"NAME={name}", *(["-e", f"VUS={vus}"] if vus else []),
       "k6", "run", "--quiet", "/scripts/ladder.js", timeout=120)
    cpu = stop_cpu()
    m = json.loads((RES / "k6" / f"{name}.json").read_text())
    g = lambda k: m.get(k, {}).get("values", {})
    d = g("http_req_duration{scenario:measure}")
    failed = g("http_req_failed{scenario:measure}").get("rate", 0)
    dropped = g("dropped_iterations{scenario:measure}").get("count", 0)
    iters = g("iterations{scenario:measure}").get("count", 0)
    drop_pct = 100 * dropped / max(1, dropped + iters)
    ok = d.get("p(99)", 1e9) <= P99_LIMIT_MS and failed == 0 and drop_pct < 1
    k6_cpu = cpu.get("k6", 0)
    return {"rate": rate, "app_cpu_max_pct": cpu.get("hna-app"), "k6_cpu_max_pct": k6_cpu,
            "loadgen_limited": (not ok) and k6_cpu > 320,  # A2: > 80% of k6's 4-CPU quota
            "p50_ms": d.get("med"), "p99_ms": d.get("p(99)"), "max_ms": d.get("max"), "requests": d.get("count"),
            "failed_rate": failed, "dropped_pct": round(drop_pct, 3), "pass": ok, "k6": f"k6/{name}.json"}


def capacity(server, ep, steps=None, vus=None):
    start(server)
    step(server, ep, 500)  # warm-up step, discarded
    rows, best = [], 0
    for rate in steps or STEPS[ep]:
        r = step(server, ep, rate, vus)
        rows.append(r)
        if not r["pass"]:
            break
        best = rate
    pr = procs("hna-app")
    stop_all()
    return {"test": "capacity", "server": server, "endpoint": ep, "capacity_rps": best, "steps": rows, "vus": vus or 1000, **pr}


def run_deploy_load(base, rate, dur, slow, name, actions):
    """Start k6 (deploy.js), run actions(t_k6_start) while it runs, return parsed request rows."""
    cmd = ["docker", "compose", "--profile", "k6", "run", "--rm", "-e", f"BASE={base}", "-e", f"RATE={rate}",
           "-e", f"DUR={dur}", "-e", f"SLOW={slow}", "k6", "run", "--quiet", "--log-format", "raw", "/scripts/deploy.js"]
    t0 = time.time()
    p = sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.STDOUT, text=True)
    meta = actions(t0)
    out, _ = p.communicate(timeout=dur + 120)
    (RES / "deploy" / f"{name}.log").write_text(out)
    rows = [json.loads(l) for l in out.splitlines() if l.startswith("{")]
    return rows, meta


def classify(r):
    if 200 <= r["s"] < 300:
        return "ok"
    if r["s"] >= 500:
        return f"http_{r['s']}"
    if r["s"]:
        return f"http_{r['s']}"
    return f"err_{r['e']}"


def deploy(server, slow=50, rate=100, dur=20, signal_after=0.0):
    start(server)
    pr = procs("hna-app")

    def act(t0):
        # wait until all slow requests have started (marker files, counted across workers), then signal_after s more
        while time.time() - t0 < 60:
            n = sh(["docker", "exec", "hna-app", "sh", "-c", "ls /tmp/slow 2>/dev/null | wc -l"], check=False).strip()
            if n.isdigit() and int(n) >= slow:
                break
            time.sleep(0.1)
        time.sleep(signal_after)
        # signal time on the container clock (same clock k6 uses); docker exec adds ~0.1 s of uncertainty
        vm_now = float(sh(["docker", "exec", "hna-app", "python", "-c", "import time;print(time.time())"]))
        t_sig = time.time()
        sh(["docker", "stop", "-t", "10", "hna-app"])  # SIGTERM, SIGKILL after 10 s (Docker default)
        took = time.time() - t_sig
        return {"t_sig_vm": vm_now, "exit_after_s": round(took, 2)}

    name = f"deploy_{server}_{int(time.time())}"
    rows, meta = run_deploy_load("http://app:8000", rate, dur, slow, name, act)
    stop_all()
    ts = meta["t_sig_vm"] * 1000
    te = ts + meta["exit_after_s"] * 1000
    sl = [r for r in rows if r["k"] == "slow"]
    io_after = [r for r in rows if r["k"] == "io" and r["t0"] >= ts]
    io_drain = [r for r in io_after if r["t0"] < te]  # sent between SIGTERM and container exit
    io_before_inflight = [r for r in rows if r["k"] == "io" and r["t0"] < ts <= r["t1"]]
    count = lambda rs: dict(sorted({c: sum(1 for r in rs if classify(r) == c) for c in {classify(r) for r in rs}}.items()))
    return {"test": "deploy", "server": server, "slow_requests": len(sl), "slow_in_flight_at_signal": sum(1 for r in sl if r["t0"] < ts < r["t1"]),
            "slow_remaining_at_signal_s": round(min((r["t0"] + 1000 * 5 - ts) / 1000 for r in sl), 2) if sl else None,
            "slow_outcomes": count(sl), "slow_finished_pct": round(100 * sum(1 for r in sl if classify(r) == "ok") / max(1, len(sl)), 1),
            "io_inflight_at_signal_outcomes": count(io_before_inflight), "io_after_signal": len(io_after),
            "io_after_signal_outcomes": count(io_after),
            "io_during_drain": len(io_drain), "io_during_drain_outcomes": count(io_drain), "exit_after_s": meta["exit_after_s"], "log": f"deploy/{name}.log", **pr}


def rolling(server, rate=300, dur=80):
    start(server, services=("app1", "app2", "nginx"))
    time.sleep(1)

    def act(t0):
        ev = []
        time.sleep(max(0, t0 + 10 - time.time()))
        for c in ("hna-app1", "hna-app2"):
            t = time.time(); sh(["docker", "stop", "-t", "10", c]); ev.append({"stop": c, "t": t, "took_s": round(time.time() - t, 2)})
            sh(["docker", "start", c]); ok = healthy(c); ev.append({"start": c, "healthy": ok, "t": time.time()})
            time.sleep(15)  # A2: longer than nginx's default fail_timeout (10 s), so nginx has the replica back
        return {"events": ev}

    name = f"rolling_{server}_{int(time.time())}"
    rows, meta = run_deploy_load("http://nginx:80", rate, dur, 0, name, act)
    stop_all()
    fails = [r for r in rows if classify(r) != "ok"]
    out = {}
    for r in fails:
        out[classify(r)] = out.get(classify(r), 0) + 1
    return {"test": "rolling", "server": server, "requests": len(rows), "failed": len(fails),
            "failed_pct": round(100 * len(fails) / max(1, len(rows)), 4), "failed_by_kind": out,
            "events": meta["events"], "log": f"deploy/{name}.log"}


def memory(server):
    start(server)
    time.sleep(30)
    idle = mem_mb("hna-app")
    name = f"mem_{server}_{int(time.time())}"
    p = sp.Popen(["docker", "compose", "--profile", "k6", "run", "--rm", "-e", "TARGET=http://app:8000/io", "-e", "RATE=500",
                  "-e", f"NAME={name}", "k6", "run", "--quiet", "/scripts/ladder.js"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    time.sleep(30)
    load = mem_mb("hna-app")
    p.wait(timeout=120)
    pr = procs("hna-app")
    stop_all()
    return {"test": "memory", "server": server, "idle_mb": idle, "load_mb": load, **pr}


# ---------- drivers ----------

def record(path, row, rnd, order, swap0, vers):
    row.update(round=rnd, order=order, ts=time.strftime("%Y-%m-%dT%H:%M:%S"), swap_before_mb=swap0, swap_after_mb=swap_mb(),
               versions=vers, limits={"app": "2 CPU / 1 GB each", "k6": "4 CPU"})
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps({k: v for k, v in row.items() if k not in ("steps", "versions", "events")}), flush=True)


def run_cells(cells, path, rounds):
    done = set()
    if path.exists():
        done = {json.loads(l)["cell"] for l in path.read_text().splitlines() if l.strip()}
    vers = versions()
    swap_start = swap_mb()
    for rnd in rounds:
        order = list(cells)
        random.Random(rnd).shuffle(order)
        for i, (cid, fn) in enumerate(order):
            cell = f"{cid}|{rnd}"
            if cell in done:
                continue
            swap0 = guard()
            if swap0 - swap_start > 1024:
                sys.exit("STOP: swap grew > 1 GB")
            row = fn()
            row["cell"] = cell
            record(path, row, rnd, i, swap0, vers)


def cells_all():
    c = []
    for s in SERVERS:
        for ep in ("json", "io"):
            c.append((f"cap|{s}|{ep}", lambda s=s, ep=ep: capacity(s, ep)))
        c.append((f"deploy|{s}", lambda s=s: deploy(s)))
        c.append((f"rolling|{s}", lambda s=s: rolling(s)))
        c.append((f"memory|{s}", lambda s=s: memory(s)))
    return c


def selftest():
    sh(["docker", "compose", "build"], timeout=900)
    for s in SERVERS:
        start(s)
        print(s, "healthy", procs("hna-app"))
        stop_all()
    print("versions", json.dumps(versions()))
    print("SELFTEST PASS")


def probe():
    """One pass of every test with a short ladder, to check the harness and the noise before the full run."""
    cells = []
    for s in SERVERS:
        cells.append((f"cap|{s}|json", lambda s=s: capacity(s, "json", [2000, 4000, 8000])))
        cells.append((f"deploy|{s}", lambda s=s: deploy(s)))
        cells.append((f"memory|{s}", lambda s=s: memory(s)))
    cells.append(("rolling|uvicorn", lambda: rolling("uvicorn")))
    cells.append(("rolling|hypercorn", lambda: rolling("hypercorn")))
    run_cells(cells, RES / "probe.jsonl", ["p1"])


if __name__ == "__main__":
    {"selftest": selftest, "probe": probe,
     "matrix": lambda: run_cells(cells_all(), RES / "runs.jsonl", ["r1", "r2", "r3"]),
     # A4: deploy/rolling/memory for rounds 2-3, then one capacity round (r1) with the fixed 1,000-connection pool
     "a4": lambda: (run_cells([c for c in cells_all() if not c[0].startswith("cap|")], RES / "runs.jsonl", ["r2", "r3"]),
                    run_cells([c for c in cells_all() if c[0].startswith("cap|")], RES / "runs.jsonl", ["r1"])),
     # A5: capacity rounds 2-3, then the Granian /io follow-up (separate file, not scored)
     "a5": lambda: (run_cells([c for c in cells_all() if c[0].startswith("cap|")], RES / "runs.jsonl", ["r2", "r3"]),
                    run_cells([("fu|granian|vus250", lambda: capacity("granian", "io", vus=250)),
                               ("fu|granian_bp4096", lambda: capacity("granian_bp4096", "io")),
                               ("fu|granian_asyncio", lambda: capacity("granian_asyncio", "io"))],
                              RES / "followup_granian.jsonl", ["f1"]))}[sys.argv[1]]()
