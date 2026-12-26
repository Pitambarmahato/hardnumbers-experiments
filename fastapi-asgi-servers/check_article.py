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

# capacity (1 round)
def ff(k):
    return C[k]["first_fail"][0] if C[k]["first_fail"] else None
cap = lambda k: n(C[k]["capacity_rps_median"]) if C[k]["capacity_rps_median"] else "none passed"
for s, nm in NAME.items():
    exp[f"cap {s}"] = f"| {nm} | {cap(s + '|json')} | {n(ff(s + '|json')['rate'])}"
    assert C[s + "|json"]["runs"] == 1 and C[s + "|io"]["runs"] == 1
exp["H1"] = f"({f1(H['H1']['granian_over_uvicorn_json'])}x)"
g = ff("granian|io")
exp["granian io"] = f"2,000: p99 {f1(g['p99_ms'] / 1000)} s, {n(g['dropped_pct'])}% dropped"
exp["granian io cpu"] = f"while the app used {n(g['app_cpu_max_pct'])}% CPU"
u = ff("uvicorn|json")
exp["uvicorn cpu"] = f"app CPU at {n(u['app_cpu_max_pct'])}% of 200%"
gj = next(r for r in rows if r["test"] == "capacity" and r["server"] == "granian" and r["endpoint"] == "json")["steps"][0]
exp["granian stalls"] = f"dropped {f2(gj['dropped_pct'])}% of requests at {n(gj['rate'])} req/s with a p99 of only {f1(gj['p99_ms'])} ms"
k6max = max(s["k6_cpu_max_pct"] for r in rows if r["test"] == "capacity" for s in r["steps"])
exp["k6"] = f"k6 peaked at {n(k6max)}% of its 400% CPU quota"
exp["io summary"] = (f"Gunicorn {n(C['gunicorn|io']['capacity_rps_median'])} req/s, Uvicorn {n(C['uvicorn|io']['capacity_rps_median'])}, "
                     f"Hypercorn {n(C['hypercorn|io']['capacity_rps_median'])}, Granian below 2,000")

# verdicts as scored
want = {"H1": "held", "H2": "falsified", "H3": "falsified", "H4": "held", "H5": "falsified"}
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
