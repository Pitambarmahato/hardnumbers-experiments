#!/usr/bin/env python3
"""Caddy vs Nginx vs Traefik as a reverse proxy: config reload under load, in-flight requests across a reload,
backend restart, throughput, memory. Stock configs plus only the routing.
Usage: python3 run.py selftest | probe | matrix
Rows go to results/<cmd>.jsonl; raw k6 output to results/k6/ and results/raw/."""
import json
import random
import re
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
RES = HERE / "results"
(RES / "k6").mkdir(parents=True, exist_ok=True)
(RES / "raw").mkdir(exist_ok=True)
PROXIES = ("nginx", "caddy", "traefik")
RELOAD = {  # swap the config to the other variant (a/b toggles the X-Cfg header), then the proxy's own reload
    "nginx": "cp /templates/nginx-{v}.conf /etc/nginx/conf.d/default.conf && nginx -s reload",
    "caddy": "cp /templates/Caddyfile-{v} /etc/caddy/Caddyfile && caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile",
    "traefik": "cp /templates/traefik-{v}.yml /dyn/d.tmp && mv /dyn/d.tmp /dyn/d.yml",  # file provider watches /dyn
}


def sh(cmd, check=True, timeout=None):
    r = sp.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def dc(*a, check=True, timeout=None):
    return sh(["docker", "compose", "--profile", "k6", *[x for p in PROXIES for x in ("--profile", p)], *a], check, timeout)


def guard():
    if "AC Power" not in sh(["pmset", "-g", "batt"]):
        sys.exit("STOP: on battery (plan stop rule)")
    m = re.search(r"used = ([\d.]+)M", sh(["sysctl", "vm.swapusage"]))
    return float(m.group(1)) if m else -1.0


def cfg_header(proxy):
    """X-Cfg header the proxy currently serves (proves which config is live)."""
    out = sp.run(["docker", "exec", f"cnt-{proxy}", "wget", "-qS", "-O", "/dev/null", "http://127.0.0.1/"],
                 capture_output=True, text=True).stderr
    m = re.search(r"X-Cfg:\s*(\w)", out, re.I)
    return m.group(1) if m else None


def start(proxy):
    stop_all()
    dc("up", "-d", "be1", "be2", proxy)
    for _ in range(60):
        if cfg_header(proxy) == "a":
            return
        time.sleep(0.5)
    raise RuntimeError(f"{proxy} not serving")


def stop_all():
    dc("rm", "-sf", *PROXIES, check=False)
    dc("up", "-d", "be1", "be2")  # backends always up (the restart test may have stopped one)


def reload(proxy, state):
    state["v"] = "b" if state["v"] == "a" else "a"
    t = time.time()
    sh(["docker", "exec", f"cnt-{proxy}", "sh", "-c", RELOAD[proxy].format(v=state["v"])])
    for _ in range(100):  # wait until the new config is live (Traefik picks the file up asynchronously)
        if cfg_header(proxy) == state["v"]:
            return {"t": t, "v": state["v"], "live_after_s": round(time.time() - t, 2)}
        time.sleep(0.05)
    return {"t": t, "v": state["v"], "live_after_s": None}


def mem_mb(container):
    s = sh(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container]).split("/")[0].strip()
    num = float(re.match(r"[\d.]+", s).group())
    return round(num * (1024 if s.endswith("GiB") else 1 if s.endswith("MiB") else 1 / 1024), 1)


def cpu_sampler():
    """Sample docker stats every 2 s in a thread; stop() returns {container: max CPU%}."""
    out, flag = {}, {"stop": False}

    def loop():
        while not flag["stop"]:
            for line in sh(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}"], check=False).splitlines():
                if line.strip():
                    n, c = line.split()
                    out.setdefault("k6" if "-k6-" in n else n, []).append(float(c.rstrip("%")))
            time.sleep(2)
    th = threading.Thread(target=loop, daemon=True)
    th.start()

    def stop():
        flag["stop"] = True
        th.join()
        return {k: max(v) for k, v in out.items()}
    return stop


def versions():
    img = {"nginx": "nginx@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de",
           "caddy": "caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0",
           "traefik": "traefik@sha256:1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09",
           "k6": "grafana/k6@sha256:3d8e5c7f1d53ec59408c2ffbd9943602a0985ffcbd4a2430ec00f3ffca89796e"}
    run = lambda *a: sp.run(["docker", "run", "--rm", *a], capture_output=True, text=True)
    return {"nginx": run("--entrypoint", "nginx", img["nginx"], "-v").stderr.strip().split("/")[-1],
            "caddy": run(img["caddy"], "caddy", "version").stdout.split()[0],
            "traefik": re.search(r"Version:\s+(\S+)", run(img["traefik"], "version").stdout).group(1),
            "k6": run(img["k6"], "version").stdout.split()[1],
            "whoami": "sha256:c4717a8d1f01"}


# ---------- tests ----------

def run_traffic(proxy, rate, dur, slow, name, actions):
    """Run k6 traffic.js against the proxy; actions(events) runs in a thread fed with live k6 output events.
    Returns (request rows, actions' result)."""
    cmd = ["docker", "compose", "--profile", "k6", "run", "--rm", "-e", f"BASE=http://cnt-{proxy}", "-e", f"RATE={rate}",
           "-e", f"DUR={dur}", "-e", f"SLOW={slow}", "k6", "run", "--quiet", "--log-format", "raw", "/scripts/traffic.js"]
    p = sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.STDOUT, text=True)
    ev = {"first": threading.Event(), "slow_started": 0, "all_slow": threading.Event(), "t_first": None}
    res = {}
    th = threading.Thread(target=lambda: res.update(out=actions(ev)), daemon=True)
    th.start()
    lines = []
    for line in p.stdout:
        lines.append(line)
        if line.startswith("{"):
            if not ev["first"].is_set():
                ev["t_first"] = time.time()
                ev["first"].set()
            if '"slow_start"' in line:
                ev["slow_started"] += 1
                if ev["slow_started"] >= slow:
                    ev["all_slow"].set()
    p.wait(timeout=dur + 120)
    th.join(timeout=120)
    (RES / "raw" / f"{name}.log").write_text("".join(lines))
    rows = [json.loads(l) for l in lines if l.startswith("{") and '"slow_start"' not in l]
    return rows, res.get("out")


def kind(r):
    if 200 <= r["s"] < 300:
        return "ok"
    return f"http_{r['s']}" if r["s"] else f"err_{r['e']}"


def count(rows):
    out = {}
    for r in rows:
        out[kind(r)] = out.get(kind(r), 0) + 1
    return dict(sorted(out.items()))


def t_reload(proxy, rate=2000, dur=60, n=5):
    start(proxy)
    state = {"v": "a"}

    def act(ev):
        ev["first"].wait(60)
        evs = []
        for i in range(1, n + 1):
            time.sleep(max(0, ev["t_first"] + 10 * i - time.time()))
            evs.append(reload(proxy, state))
        return evs

    name = f"reload_{proxy}_{int(time.time())}"
    rows, evs = run_traffic(proxy, rate, dur, 0, name, act)
    stop_all()
    win = [r for r in rows if any(e["t"] * 1000 - 1000 <= r["t0"] <= e["t"] * 1000 + 3000 for e in evs)]  # -1 s..+3 s
    fails = [r for r in rows if kind(r) != "ok"]
    return {"test": "reload", "proxy": proxy, "requests": len(rows), "failed": len(fails),
            "failed_pct": round(100 * len(fails) / max(1, len(rows)), 4), "outcomes": count(rows),
            "window_requests": len(win), "window_outcomes": count(win), "reloads": evs,
            "reloads_live": sum(1 for e in evs if e["live_after_s"] is not None), "log": f"raw/{name}.log"}


def t_inflight(proxy, slow=50, rate=200, dur=20):
    start(proxy)
    state = {"v": "a"}

    def act(ev):
        ev["all_slow"].wait(60)
        time.sleep(0.5)  # all 50 have been sent; the reload lands with ~4.5 s left on each
        return reload(proxy, state)

    name = f"inflight_{proxy}_{int(time.time())}"
    rows, e = run_traffic(proxy, rate, dur, slow, name, act)
    stop_all()
    tr = e["t"] * 1000
    sl = [r for r in rows if r["k"] == "slow"]
    infl = [r for r in sl if r["t0"] < tr < r["t1"]]
    return {"test": "inflight", "proxy": proxy, "slow_requests": len(sl), "slow_in_flight_at_reload": len(infl),
            "slow_outcomes": count(sl), "in_flight_finished_pct": round(100 * sum(kind(r) == "ok" for r in infl) / max(1, len(infl)), 1),
            "get_outcomes": count([r for r in rows if r["k"] == "get"]), "reload": e, "log": f"raw/{name}.log"}


def t_restart(proxy, rate=1000, dur=60):
    start(proxy)

    def act(ev):
        ev["first"].wait(60)
        time.sleep(max(0, ev["t_first"] + 10 - time.time()))
        t_stop = time.time()
        sh(["docker", "stop", "-t", "10", "cnt-be1"])
        stopped = time.time()
        time.sleep(max(0, ev["t_first"] + 30 - time.time()))
        t_start = time.time()
        sh(["docker", "start", "cnt-be1"])
        return {"t_stop": t_stop, "stop_took_s": round(stopped - t_stop, 2), "t_start": t_start}

    name = f"restart_{proxy}_{int(time.time())}"
    rows, e = run_traffic(proxy, rate, dur, 0, name, act)
    stop_all()
    fails = [r for r in rows if kind(r) != "ok"]
    t0, t1 = e["t_stop"] * 1000, e["t_start"] * 1000 + 15000
    return {"test": "restart", "proxy": proxy, "requests": len(rows), "failed": len(fails),
            "failed_pct": round(100 * len(fails) / max(1, len(rows)), 4), "outcomes": count(rows),
            "failed_outside_restart": sum(1 for r in fails if not t0 - 1000 <= r["t0"] <= t1),
            "first_fail_after_stop_s": round(min((r["t0"] - t0) / 1000 for r in fails), 2) if fails else None,
            "last_fail_after_stop_s": round(max((r["t0"] - t0) / 1000 for r in fails), 2) if fails else None,
            "events": e, "log": f"raw/{name}.log"}


def t_throughput(proxy, vus=200):
    start(proxy)
    name = f"tput_{proxy}_{int(time.time())}"
    stop_cpu = cpu_sampler()
    dc("run", "--rm", "-e", f"BASE=http://cnt-{proxy}", "-e", f"VUS={vus}", "-e", f"NAME={name}", "k6", "run", "--quiet",
       "/scripts/tput.js", timeout=180)
    cpu = stop_cpu()
    stop_all()
    m = json.loads((RES / "k6" / f"{name}.json").read_text())
    g = lambda k: m.get(k, {}).get("values", {})
    d = g("http_req_duration{scenario:measure}")
    n = g("http_reqs{scenario:measure}").get("count", 0)
    k6c = cpu.get("k6", 0)
    return {"test": "throughput", "proxy": proxy, "vus": vus, "rps": round(n / 30, 1), "p50_ms": d.get("med"),
            "p99_ms": d.get("p(99)"), "failed_rate": g("http_req_failed{scenario:measure}").get("rate", 0),
            "proxy_cpu_max_pct": cpu.get(f"cnt-{proxy}"), "be_cpu_max_pct": [cpu.get("cnt-be1"), cpu.get("cnt-be2")],
            "k6_cpu_max_pct": k6c, "loadgen_limited": k6c > 320, "k6": f"k6/{name}.json"}


def t_memory(proxy, conns=1000, hold=40):
    start(proxy)
    time.sleep(20)
    idle = mem_mb(f"cnt-{proxy}")
    p = sp.Popen(["docker", "compose", "--profile", "k6", "run", "--rm", "-e", f"BASE=http://cnt-{proxy}", "-e", f"VUS={conns}",
                  "-e", f"HOLD={hold}", "k6", "run", "--quiet", "/scripts/hold.js"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    time.sleep(25)
    held = mem_mb(f"cnt-{proxy}")
    est = sh(["docker", "exec", f"cnt-{proxy}", "sh", "-c", "cat /proc/net/tcp /proc/net/tcp6 2>/dev/null | awk '$4==\"01\"' | wc -l"],
             check=False).strip()
    p.wait(timeout=hold + 90)
    stop_all()
    return {"test": "memory", "proxy": proxy, "idle_mb": idle, "held_mb": held, "conns_target": conns,
            "established_tcp_in_proxy": int(est) if est.isdigit() else None}


# ---------- drivers ----------

def record(path, row, rnd, order, swap0, vers):
    row.update(round=rnd, order=order, ts=time.strftime("%Y-%m-%dT%H:%M:%S"), swap_before_mb=swap0, versions=vers,
               limits={"proxy": "1 CPU / 256 MB", "backends": "2 CPU each", "k6": "4 CPU"})
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps({k: v for k, v in row.items() if k not in ("versions", "reloads", "events", "reload")}), flush=True)


def run_cells(cells, path, rounds):
    done = {json.loads(l)["cell"] for l in path.read_text().splitlines() if l.strip()} if path.exists() else set()
    vers = versions()
    swap_start = guard()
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


TESTS = {"reload": t_reload, "inflight": t_inflight, "restart": t_restart, "throughput": t_throughput, "memory": t_memory}


def cells_all():
    return [(f"{t}|{p}", lambda f=f, p=p: f(p)) for t, f in TESTS.items() for p in PROXIES]


def selftest():
    for p in PROXIES:
        start(p)
        st = {"v": "a"}
        r1, r2 = reload(p, st), reload(p, st)
        print(p, "serving a; reload ->", r1["v"], r1["live_after_s"], "s; reload ->", r2["v"], r2["live_after_s"], "s")
        assert r1["live_after_s"] is not None and r2["live_after_s"] is not None
    stop_all()
    print("versions", json.dumps(versions()))
    print("SELFTEST PASS")


if __name__ == "__main__":
    {"selftest": selftest,
     "probe": lambda: run_cells(cells_all(), RES / "probe.jsonl", ["p1"]),
     "matrix": lambda: run_cells(cells_all(), RES / "runs.jsonl", ["r1", "r2", "r3"])}[sys.argv[1]]()
