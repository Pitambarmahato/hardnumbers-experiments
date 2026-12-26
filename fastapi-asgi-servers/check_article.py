#!/usr/bin/env python3
"""Check the article draft against results/: every expected figure must appear verbatim in the draft.
Usage: python3 check_article.py <draft.md>"""
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

HERE = Path(__file__).parent
A = json.loads((HERE / "results" / "analysis.json").read_text())
rows = [json.loads(l) for l in (HERE / "results" / "runs.jsonl").read_text().splitlines() if l.strip()]
probe = [json.loads(l) for l in (HERE / "results" / "probe.jsonl").read_text().splitlines() if l.strip()]
md = Path(sys.argv[1]).read_text()
C, D, R, M, H = A["capacity"], A["deploy"], A["rolling"], A["memory"], A["hypotheses"]
q = lambda x, p: Decimal(str(x)).quantize(Decimal(p), ROUND_HALF_UP)
n = lambda x: f"{int(q(x, '1')):,}"
f1 = lambda x: str(q(x, "0.1"))
f2 = lambda x: str(q(x, "0.01"))
NAME = {"uvicorn": "Uvicorn", "gunicorn": "Gunicorn", "granian": "Granian", "hypercorn": "Hypercorn"}
K6 = {"err_1220": "connection reset by peer", "err_1212": "connection refused"}
exp = {}

# SIGTERM
for s, nm in NAME.items():
    d = D[s]
    assert d["slow_finished_pct"] == [100.0] * 3 and d["slow_in_flight"] == [50] * 3
    exp[f"drain row {s}"] = (f"| {nm} | 100% (3 of 3 rounds) | {f2(d['exit_after_s_median'])} s | "
                             f"{', '.join(map(str, d['drain_requests']))} | {', '.join(map(str, d['drain_ok']))} |")
    exp[f"drain pct {s}"] = f"{f1(d['drain_ok_pct_median'])}%"
    assert max(d["exit_after_s"]) < 10  # no SIGKILL
assert all(4.7 < x < 5.0 for s in NAME for x in D[s]["slow_remaining_s"])
exp["remaining"] = "about 4.9 s left"
tot = lambda s, k: D[s]["drain_outcomes_total"].get(k, 0)
exp["uvicorn reset"] = f"| Uvicorn | connection reset by peer | {n(tot('uvicorn', 'err_1220'))} |"
exp["gunicorn refused"] = f"| Gunicorn | connection refused | {n(tot('gunicorn', 'err_1212'))} |"
exp["granian refused"] = f"| Granian | connection refused | {n(tot('granian', 'err_1212'))} |"
exp["hypercorn"] = f"{n(tot('hypercorn', 'err_1050'))} timeouts, {n(tot('hypercorn', 'err_1220'))} resets"
fail_lo = 100 - max(D[s]["drain_ok_pct_median"] for s in NAME)
fail_hi = 100 - min(D[s]["drain_ok_pct_median"] for s in NAME)
exp["meta range"] = f"{n(fail_lo)}-{f1(fail_hi)}% of new ones failed"

# rolling
assert all(R[s]["failed_pct_median"] == 0 for s in NAME)
rr = {r["requests"] for r in rows if r["test"] == "rolling"}
assert len(rr) == 1 and sum(1 for r in rows if r["test"] == "rolling" and r["failed"] == 0) == 12
exp["rolling n"] = f"out of {n(rr.pop())} requests per run"
pr = {r["server"]: r["failed_pct"] for r in probe if r["test"] == "rolling"}
exp["probe uv"] = f"Uvicorn then failed {f2(pr['uvicorn'])}% of requests and Hypercorn {f2(pr['hypercorn'])}%"

# memory
for s, nm in NAME.items():
    exp[f"mem {s}"] = f"| {nm} | {f1(M[s]['idle_mb_median'])} | {f1(M[s]['load_mb_median'])} | {M[s]['processes'][0]} |"
r1 = {r["server"]: r["load_mb"] for r in rows if r["test"] == "memory" and r["round"] == "r1"}
exp["mem r1"] = f"(Uvicorn {f1(r1['uvicorn'])}, Granian {f1(r1['granian'])} MB)"
exp["H5"] = f"Granian used {f2(H['H5']['granian_over_uvicorn_idle'])}x Uvicorn's idle memory"

# capacity (3 rounds, A5)
for s_, nm in NAME.items():
    cj, ci = C[s_ + "|json"], C[s_ + "|io"]
    assert cj["runs"] == 3 and ci["runs"] == 3
    exp[f"cap {s_}"] = (f"| {nm} | {', '.join(n(x) for x in cj['capacity_rps_rounds'])} | {n(cj['capacity_rps_median'])} | "
                        f"{', '.join(n(x) for x in ci['capacity_rps_rounds'])} | {n(ci['capacity_rps_median'])} |")
exp["H1"] = f"it reached {f1(H['H1']['granian_over_uvicorn_json'])}x"
assert H["H1"]["verdict"] == "falsified"
r1cap = {s_: next(r["capacity_rps"] for r in rows if r["test"] == "capacity" and r["server"] == s_ and r["endpoint"] == "json" and r["round"] == "r1") for s_ in NAME}
exp["H1 r1"] = f"held ({f1(r1cap['granian'] / r1cap['uvicorn'])}x on round 1 alone)"
exp["json medians"] = (f"Gunicorn {n(C['gunicorn|json']['capacity_rps_median'])} req/s, Uvicorn {n(C['uvicorn|json']['capacity_rps_median'])}, "
                       f"Granian {n(C['granian|json']['capacity_rps_median'])}, Hypercorn {n(C['hypercorn|json']['capacity_rps_median'])}")
g = C["gunicorn|io"]["capacity_rps_rounds"]
exp["gunicorn range"] = f"ranged from {n(min(g))} to {n(max(g))}"
assert max(g) / min(g) == 7
FM = A["first_fail_max_ms"]
others = [FM[s_] for s_ in ("uvicorn", "gunicorn", "hypercorn")]
exp["short stalls"] = f"between {f2(min(o['min'] for o in others) / 1000)} and {f1(max(o['max'] for o in others) / 1000)} s"
exp["granian stalls"] = f"between {f1(FM['granian']['min'] / 1000)} and {f1(FM['granian']['max'] / 1000)} s"
exp["granian kf"] = f"stuck {f1(FM['granian']['min'] / 1000)} to {f1(FM['granian']['max'] / 1000)} s"
assert FM["granian"]["n"] == 6
gio = [r for r in rows if r["test"] == "capacity" and r["server"] == "granian" and r["endpoint"] == "io"]
assert len(gio) == 3 and all(r["capacity_rps"] == 0 and r["steps"][0]["rate"] == 2000 and f1(r["steps"][0]["p99_ms"] / 1000) == "29.6" for r in gio)
u3 = next(r for r in rows if r["test"] == "capacity" and r["server"] == "uvicorn" and r["endpoint"] == "io" and r["round"] == "r3")["steps"][0]
assert u3["rate"] == 2000 and not u3["pass"]
exp["uvicorn r3"] = f"at {n(u3['app_cpu_max_pct'])}% of its 200% CPU"
k6max = max(s["k6_cpu_max_pct"] for r in rows if r["test"] == "capacity" for s in r["steps"])
exp["k6"] = f"k6 peaked at {n(k6max)}% of its 400% CPU quota"
sw = [r["swap_before_mb"] for r in rows]
exp["swap"] = f"ranged from {f1(min(sw) / 1024)} to {f1(max(sw) / 1024)} GB"
# follow-up (1 run each)
F = A["followup_granian"]
a, b, c = F["granian|vus250"]["steps"], F["granian_bp4096"]["steps"][0], F["granian_asyncio"]["steps"][0]
assert [x["pass"] for x in a] == [True, True, False]
exp["fu 250"] = (f"passed 2,000 and 4,000 (p99 {n(a[0]['p99_ms'])} and {n(a[1]['p99_ms'])} ms); failed 6,000 with "
                 f"{f1(a[2]['dropped_pct'])}% dropped, slowest request {n(a[2]['max_ms'])} ms")
exp["fu bp"] = f"2,000: p99 {n(b['p99_ms'])} ms, {n(b['dropped_pct'])}% dropped, slowest request {n(b['max_ms'])} ms"
assert b["max_ms"] < 1000
exp["fu asyncio"] = f"2,000: p99 {f1(c['p99_ms'] / 1000)} s, {f1(c['dropped_pct'])}% dropped"

# verdicts as scored
want = {"H1": "falsified", "H2": "falsified", "H3": "falsified", "H4": "held", "H5": "falsified"}
assert {k: v["verdict"] for k, v in H.items()} == want, H
v = A["versions"]
for k in ("fastapi", "uvicorn", "gunicorn", "granian", "hypercorn"):
    exp[f"ver {k}"] = v[k]
exp["ver k6"], exp["ver nginx"] = f"k6 {v['k6']}", f"nginx {v['nginx']}"

bad = [f"{k}: {x!r}" for k, x in exp.items() if x not in md]
print(f"{len(exp) - len(bad)}/{len(exp)} expected figures found")
for b in bad:
    print("MISSING", b)
sys.exit(1 if bad else 0)
