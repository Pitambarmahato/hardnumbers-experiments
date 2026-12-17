#!/usr/bin/env python3
"""Runner: FastAPI vs Fastify as an LLM token relay (SSE and WebSocket).

  python3 run.py selftest     # checks the helpers, no Docker
  python3 run.py probe        # Session 1: one round, SSE ladder + disconnect test
  python3 run.py matrix       # Session 3: 3 rounds, everything (resumable)

One row per cell in results/runs.jsonl; per-answer rows in results/answers/.
"""
import gzip
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
RUNS = RES / "runs.jsonl"
STEPS = [50, 100, 150, 200, 300, 400, 500, 600, 800, 1000, 1500, 2000]  # amendments A1, A2
RAMP, HOLD, DRAIN = 5, 30, 15
ABORT_N, ABORT_AFTER = 200, 2
PASS_TTFT_P99_MS, PASS_DELIVERED = 500, 0.99
HARNESS_CPU_MAX = 160.0  # % of one core; loadgen and fake-llm have 2 CPUs each -> 80%
SWAP_GROWTH_MAX_MB = 1024
FAKE = "http://127.0.0.1:19090"
URLS = {
    ("direct", "upstream"): "http://fake-llm:9000/v1/chat/completions",
    ("fastapi", "sse"): "http://fastapi:8000/sse", ("fastapi", "ws"): "ws://fastapi:8000/ws",
    ("fastify", "sse"): "http://fastify:8000/sse", ("fastify", "ws"): "ws://fastify:8000/ws",
    ("fastify", "ws-abort"): "ws://fastify:8000/ws-abort",  # follow-up check only
}


def sh(*cmd, check=True, timeout=900):
    return subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, check=check, timeout=timeout)


def compose(*args, **kw):
    return sh("docker", "compose", "--profile", "fastapi", "--profile", "fastify", "--profile", "tools", *args, **kw)


def swap_mb():
    out = sh("sysctl", "-n", "vm.swapusage").stdout
    return float(re.search(r"used = ([\d.]+)M", out).group(1))


def on_battery():
    return "Battery Power" in sh("pmset", "-g", "batt").stdout


def fake(path, method="GET"):
    req = urllib.request.Request(FAKE + path, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def parse_mem_mb(s):
    """docker stats MemUsage like '123.4MiB / 1GiB' -> MiB."""
    v = s.split("/")[0].strip()
    m = re.match(r"([\d.]+)\s*([KMG]i?B|B)", v)
    num, unit = float(m.group(1)), m.group(2)
    return num * {"B": 1 / 2**20, "KiB": 1 / 1024, "KB": 1 / 1024, "MiB": 1, "MB": 1, "GiB": 1024, "GB": 1024}[unit]


class Sampler(threading.Thread):
    """docker stats every ~2 s for the stack's containers."""

    def __init__(self):
        super().__init__(daemon=True)
        self.samples, self.stop = [], threading.Event()

    def run(self):
        while not self.stop.is_set():
            t = time.time()
            out = sh("docker", "stats", "--no-stream", "--format", "{{json .}}", check=False).stdout
            for line in out.splitlines():
                d = json.loads(line)
                if not d["Name"].startswith("hnstream-"):
                    continue
                svc = d["Name"].split("-")[1]
                self.samples.append({"t": t, "svc": svc, "cpu": float(d["CPUPerc"].rstrip("%")),
                                     "mem_mb": parse_mem_mb(d["MemUsage"])})
            self.stop.wait(max(0.0, 2 - (time.time() - t)))

    def summary(self, t_from, t_to):
        out = {}
        for svc in {s["svc"] for s in self.samples}:
            xs = [s for s in self.samples if s["svc"] == svc and t_from <= s["t"] <= t_to]
            if xs:
                out[svc] = {"cpu_med": statistics.median(x["cpu"] for x in xs),
                            "cpu_max": max(x["cpu"] for x in xs),
                            "mem_med_mb": statistics.median(x["mem_mb"] for x in xs),
                            "mem_max_mb": max(x["mem_mb"] for x in xs), "samples": len(xs)}
        return out


def loadgen(mode, url, n, label, out_name, abort_after=0, ramp=RAMP, hold=HOLD, drain=DRAIN):
    args = ["run", "--rm", "-T", "loadgen", "-mode", mode, "-url", url, "-n", str(n),
            "-ramp", f"{ramp}s", "-hold", f"{hold}s", "-drain", f"{drain}s", "-label", label]
    if abort_after:
        args += ["-abort-after", f"{abort_after}s"]
    if out_name:
        args += ["-out", f"/results/answers/{out_name}.jsonl.gz"]
    r = compose(*args, check=False, timeout=600)
    lines = [l for l in r.stdout.strip().splitlines() if l.startswith("{")]
    if r.returncode != 0 or not lines:
        raise RuntimeError(f"loadgen failed rc={r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return json.loads(lines[-1])


def versions():
    v = {"date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
         "host": f"{platform.system()} {platform.machine()}",
         "docker": sh("docker", "version", "--format", "{{.Server.Version}}").stdout.strip()}
    v["fastapi_freeze"] = compose("run", "--rm", "-T", "--entrypoint", "cat", "fastapi", "/app/freeze.txt").stdout.split()
    ls = compose("run", "--rm", "-T", "--entrypoint", "cat", "fastify", "/app/npm-ls.txt").stdout
    v["fastify_top"] = [l.strip("├─└ ") for l in ls.splitlines()[1:4]]
    v["python"] = compose("run", "--rm", "-T", "--entrypoint", "python", "fastapi", "-V").stdout.strip()
    v["node"] = compose("run", "--rm", "-T", "--entrypoint", "node", "fastify", "-v").stdout.strip()
    return v


def start_server(fw):
    for other in ("fastapi", "fastify"):
        compose("stop", other, check=False)
        compose("rm", "-f", other, check=False)
    compose("up", "-d", "--force-recreate", "fake-llm")
    time.sleep(2)
    if fw != "direct":
        compose("up", "-d", fw)
        time.sleep(4)


def done_keys():
    if not RUNS.exists():
        return set()
    return {json.loads(l)["key"] for l in RUNS.read_text().splitlines() if l.strip()}


def record(row):
    RES.mkdir(exist_ok=True)
    with RUNS.open("a") as f:
        f.write(json.dumps(row) + "\n")


def guard():
    while on_battery():
        print("  on battery: waiting for AC", flush=True)
        time.sleep(60)


def passed(s):
    return (s["errors"] == 0 and s["delivered"] >= PASS_DELIVERED and s["ttft_p99_ms"] <= PASS_TTFT_P99_MS
            and s["answers"] > 0)


def load_cell(fw, transport, n, rnd, order, ver):
    key = f"load|{fw}|{transport}|{n}|r{rnd}"
    guard()
    start_server(fw)
    mode = "upstream" if fw == "direct" else transport
    url = URLS[(fw, mode)]
    loadgen(mode, url, 50, "warmup", None, ramp=1, hold=8, drain=8)  # discarded
    fake("/reset", "POST")
    swap0 = swap_mb()
    smp = Sampler()
    smp.start()
    t0 = time.time()
    s = loadgen(mode, url, n, key, key.replace("|", "_"))
    t1 = time.time()
    smp.stop.set()
    smp.join()
    res = smp.summary(t0 + RAMP + 1, t0 + RAMP + HOLD)
    fs = json.loads(fake("/stats"))
    row = {"key": key, "kind": "load", "fw": fw, "transport": transport, "n": n, "round": rnd, "order": order,
           "summary": s, "resources": res, "fake_finished": fs["finished"], "swap_before_mb": swap0,
           "swap_after_mb": swap_mb(), "passed": passed(s), "wall_s": round(t1 - t0, 1), "versions": ver}
    harness = [svc for svc in ("loadgen", "fake") if res.get(svc, {}).get("cpu_med", 0) > HARNESS_CPU_MAX]
    row["harness_saturated"] = harness
    row["swap_growth_flag"] = row["swap_after_mb"] - swap0 > SWAP_GROWTH_MAX_MB
    record(row)
    srv = res.get(fw, {})
    print(f"  {key}: pass={row['passed']} ttft p50/p99 {s['ttft_p50_ms']}/{s['ttft_p99_ms']} ms "
          f"gap p99 {s['gap_p99_ms']} deliv {s['delivered']:.4f} err {s['errors']} inc {s['incomplete']} "
          f"cpu {srv.get('cpu_med', 0):.0f}% mem {srv.get('mem_med_mb', 0):.0f}MB "
          f"lg {res.get('loadgen', {}).get('cpu_med', 0):.0f}% fake {res.get('fake', {}).get('cpu_med', 0):.0f}% "
          f"swap {swap0:.0f}->{row['swap_after_mb']:.0f}", flush=True)
    if fw == "direct" and not row["passed"]:
        # nothing under test is in this path: a failure means the host is adding delay
        raise SystemExit(f"STOP RULE: no-framework baseline failed at {key}")
    if harness or row["swap_growth_flag"]:
        raise SystemExit(f"STOP RULE: harness_saturated={harness} swap_growth={row['swap_growth_flag']} at {key}")
    return row


def ladder(fw, transport, rnd, order, ver, steps=STEPS):
    seen = {json.loads(l)["key"]: json.loads(l) for l in RUNS.read_text().splitlines()} if RUNS.exists() else {}
    failed_after = None
    for n in steps:
        key = f"load|{fw}|{transport}|{n}|r{rnd}"
        row = seen.get(key) or load_cell(fw, transport, n, rnd, order, ver)
        if not row["passed"]:
            if failed_after is not None:
                return
            failed_after = n


def disconnect_cell(fw, transport, rnd, order, ver):
    key = f"disconnect|{fw}|{transport}|r{rnd}"
    if key in done_keys():
        return
    guard()
    start_server(fw)
    url = URLS[(fw, transport)]
    loadgen("ws" if transport.startswith("ws") else transport, url, 50, "warmup", None, ramp=1, hold=8, drain=8)
    fake("/reset", "POST")
    s = loadgen("ws" if transport.startswith("ws") else transport, url, ABORT_N, key, key.replace("|", "_"), abort_after=ABORT_AFTER, ramp=2)
    time.sleep(10)  # let any leaked upstream streams finish (6 s answers)
    fs = json.loads(fake("/stats?full=1"))
    with gzip.open(RES / "answers" / f"{key.replace('|', '_')}.jsonl.gz", "rt") as f:
        client = {r["rid"]: r for r in map(json.loads, f)}
    pairs = []
    for u in fs.get("records") or []:
        c = client.get(u["rid"])
        if not c or not c.get("close_ns"):
            continue
        pairs.append({"rid": u["rid"], "client_tokens": c["tokens"], "upstream_chunks": u["chunks"],
                      "extra_chunks": u["chunks"] - c["tokens"], "upstream_canceled": u["canceled"],
                      "upstream_end_after_close_s": (u["end_ns"] - c["close_ns"]) / 1e9})
    ex = [p["extra_chunks"] for p in pairs]
    lag = [p["upstream_end_after_close_s"] for p in pairs]
    row = {"key": key, "kind": "disconnect", "fw": fw, "transport": transport, "round": rnd, "order": order,
           "summary": s, "pairs": len(pairs), "fake_open_after": fs["open"],
           "extra_chunks_median": statistics.median(ex) if ex else None,
           "extra_chunks_max": max(ex) if ex else None,
           "upstream_end_after_close_median_s": statistics.median(lag) if lag else None,
           "upstream_end_after_close_max_s": max(lag) if lag else None,
           "upstream_completed": sum(1 for p in pairs if not p["upstream_canceled"]),
           "versions": ver, "pair_rows": pairs}
    record(row)
    print(f"  {key}: pairs {len(pairs)} extra chunks med {row['extra_chunks_median']} max {row['extra_chunks_max']} "
          f"upstream ended +{row['upstream_end_after_close_median_s']}s med (max +{row['upstream_end_after_close_max_s']}s) "
          f"completed-anyway {row['upstream_completed']}/{len(pairs)} open-after {fs['open']}", flush=True)


def selftest():
    assert abs(parse_mem_mb("123.4MiB / 1GiB") - 123.4) < 1e-9
    assert abs(parse_mem_mb("1.5GiB / 2GiB") - 1536) < 1e-9
    assert abs(parse_mem_mb("512KiB / 1GiB") - 0.5) < 1e-9
    ok = {"errors": 0, "delivered": 1.0, "ttft_p99_ms": 499, "answers": 10}
    assert passed(ok)
    assert not passed({**ok, "ttft_p99_ms": 501})
    assert not passed({**ok, "delivered": 0.98})
    assert not passed({**ok, "errors": 1})
    assert not passed({**ok, "answers": 0})
    print("selftest PASS")


def main():
    global RUNS
    cmd = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if cmd == "selftest":
        return selftest()
    (RES / "answers").mkdir(parents=True, exist_ok=True)
    compose("build", "-q")
    ver = versions()
    print(json.dumps({k: ver[k] for k in ("python", "node", "docker", "fastify_top")}), flush=True)
    if cmd == "probe":
        RUNS = RES / "probe.jsonl"
        for fw in ("fastapi", "fastify"):
            print(f"## probe ladder {fw} sse", flush=True)
            ladder(fw, "sse", 0, 0, ver, steps=[100, 1000, 2000, 4000])
        for fw in ("fastapi", "fastify"):
            for tr in ("sse", "ws"):
                print(f"## probe disconnect {fw} {tr}", flush=True)
                disconnect_cell(fw, tr, 0, 0, ver)
        return
    if cmd == "followup":  # disconnect test for the AbortController fix, after the locked run
        RUNS = RES / "followup.jsonl"
        for rnd in (1, 2, 3):
            disconnect_cell("fastify", "ws-abort", rnd, 0, ver)
        return
    if cmd == "matrix":
        cells = [("fastapi", "sse"), ("fastify", "sse"), ("fastapi", "ws"), ("fastify", "ws")]
        for rnd in range(1, 4):
            rot = cells[rnd - 1:] + cells[:rnd - 1]
            print(f"### round {rnd} order {rot}", flush=True)
            ladder("direct", "upstream", rnd, 0, ver)
            for order, (fw, tr) in enumerate(rot, 1):
                print(f"## ladder {fw} {tr} r{rnd}", flush=True)
                ladder(fw, tr, rnd, order, ver)
            for order, (fw, tr) in enumerate(rot, 1):
                disconnect_cell(fw, tr, rnd, order, ver)
        print("### matrix done", flush=True)
        return
    raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
