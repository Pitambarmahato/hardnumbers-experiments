#!/usr/bin/env python3
"""Build results/analysis.json and results/tables.md from results/runs.jsonl; score H1-H5 exactly as locked.
Usage: python3 analyze.py"""
import json
import statistics as st
from pathlib import Path

HERE = Path(__file__).parent
RES = HERE / "results"
rows = [json.loads(l) for l in (RES / "runs.jsonl").read_text().splitlines() if l.strip()]
SERVERS = ["uvicorn", "gunicorn", "granian", "hypercorn"]
# k6 error codes (grafana.com/docs/k6/latest/javascript-api/error-codes/)
K6 = {"err_1000": "generic error", "err_1050": "request timeout (30 s)", "err_1211": "dial timeout",
      "err_1212": "connection refused", "err_1213": "dial unknown error", "err_1220": "connection reset by peer"}
med = lambda xs: st.median(xs) if xs else None
by = lambda **kw: [r for r in rows if all(r.get(k) == v for k, v in kw.items())]


def sum_counts(dicts):
    out = {}
    for d in dicts:
        for k, v in d.items():
            out[k] = out.get(k, 0) + v
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


A = {"n_rows": len(rows), "rounds": sorted({r["round"] for r in rows}), "versions": rows[0]["versions"], "k6_codes": K6,
     "capacity": {}, "deploy": {}, "rolling": {}, "memory": {}}

for s in SERVERS:
    for ep in ("json", "io"):
        rs = by(test="capacity", server=s, endpoint=ep)
        caps = [r["capacity_rps"] for r in rs]
        fails = [r["steps"][-1] for r in rs if not r["steps"][-1]["pass"]]
        A["capacity"][f"{s}|{ep}"] = {
            "runs": len(rs), "capacity_rps_median": med(caps), "capacity_rps_rounds": caps,
            "top_step_passed_all": sum(1 for r in rs if r["steps"][-1]["pass"]),
            "first_fail": [{k: f.get(k) for k in ("rate", "p99_ms", "max_ms", "dropped_pct", "failed_rate", "app_cpu_max_pct", "k6_cpu_max_pct", "loadgen_limited")} for f in fails],
            "p99_ms_at": {str(rate): med([x["p99_ms"] for r in rs for x in r["steps"] if x["rate"] == rate and x["pass"]])
                          for rate in (4000, 8000, 12000, 16000)},
            "processes": sorted({r["processes"] for r in rs})}
    rs = by(test="deploy", server=s)
    A["deploy"][s] = {
        "runs": len(rs), "slow_in_flight": [r["slow_in_flight_at_signal"] for r in rs],
        "slow_remaining_s": [r["slow_remaining_at_signal_s"] for r in rs],
        "slow_finished_pct": [r["slow_finished_pct"] for r in rs], "slow_finished_pct_median": med([r["slow_finished_pct"] for r in rs]),
        "exit_after_s": [r["exit_after_s"] for r in rs], "exit_after_s_median": med([r["exit_after_s"] for r in rs]),
        "drain_requests": [r["io_during_drain"] for r in rs],
        "drain_ok": [r["io_during_drain_outcomes"].get("ok", 0) for r in rs],
        "drain_ok_pct_median": med([100 * r["io_during_drain_outcomes"].get("ok", 0) / max(1, r["io_during_drain"]) for r in rs]),
        "drain_outcomes_total": sum_counts([r["io_during_drain_outcomes"] for r in rs]),
        "after_exit_outcomes_total": sum_counts([{k: v - r["io_during_drain_outcomes"].get(k, 0) for k, v in r["io_after_signal_outcomes"].items()} for r in rs])}
    rs = by(test="rolling", server=s)
    A["rolling"][s] = {"runs": len(rs), "failed_pct": [r["failed_pct"] for r in rs], "failed_pct_median": med([r["failed_pct"] for r in rs]),
                       "failed": [r["failed"] for r in rs], "requests": [r["requests"] for r in rs],
                       "failed_by_kind_total": sum_counts([r["failed_by_kind"] for r in rs])}
    rs = by(test="memory", server=s)
    A["memory"][s] = {"runs": len(rs), "idle_mb": [r["idle_mb"] for r in rs], "idle_mb_median": med([r["idle_mb"] for r in rs]),
                      "load_mb": [r["load_mb"] for r in rs], "load_mb_median": med([r["load_mb"] for r in rs]),
                      "processes": sorted({r["processes"] for r in rs})}

C, D, R, M = A["capacity"], A["deploy"], A["rolling"], A["memory"]
H = {}
r1 = C["granian|json"]["capacity_rps_median"] / C["uvicorn|json"]["capacity_rps_median"]
H["H1"] = {"granian_over_uvicorn_json": round(r1, 3), "verdict": "held" if r1 >= 1.5 else "falsified" if r1 < 1.2 else "inconclusive"}
io3 = {s: C[f"{s}|io"]["capacity_rps_median"] for s in ("uvicorn", "gunicorn", "granian")}
spread = max(io3.values()) / min(io3.values()) - 1 if min(io3.values()) else float("inf")  # a server that passed no step = unbounded spread
H["H2"] = {"io_capacity": io3, "spread_pct": round(100 * spread, 1) if spread != float("inf") else None, "verdict": "held" if spread <= 0.20 else "falsified" if spread > 0.35 else "inconclusive"}
hy = D["hypercorn"]["slow_finished_pct_median"]
others = {s: D[s]["slow_finished_pct_median"] for s in ("uvicorn", "gunicorn", "granian")}
H["H3"] = {"hypercorn_finished_pct": hy, "others_finished_pct": others,
           "verdict": "falsified" if hy >= 50 or min(others.values()) < 50 else "held" if hy < 10 and min(others.values()) >= 90 else "inconclusive"}
worst = max(R[s]["failed_pct_median"] for s in SERVERS)
H["H4"] = {"failed_pct_median": {s: R[s]["failed_pct_median"] for s in SERVERS}, "worst": worst,
           "verdict": "held" if worst <= 0.1 else "falsified" if worst > 1 else "inconclusive"}
r5 = M["granian"]["idle_mb_median"] / M["uvicorn"]["idle_mb_median"]
H["H5"] = {"granian_over_uvicorn_idle": round(r5, 3), "verdict": "held" if r5 <= 0.6 else "falsified" if r5 > 0.85 else "inconclusive"}
A["hypotheses"] = H
# A5 follow-up (not pre-registered, not scored): Granian /io variants, 1 run each
FU = RES / "followup_granian.jsonl"
if FU.exists():
    A["followup_granian"] = {r["server"] + ("" if r["vus"] == 1000 else f"|vus{r['vus']}"): {
        "vus": r["vus"], "capacity_rps": r["capacity_rps"],
        "steps": [{k: st[k] for k in ("rate", "p50_ms", "p99_ms", "max_ms", "dropped_pct", "app_cpu_max_pct", "pass")} for st in r["steps"]]}
        for r in map(json.loads, FU.read_text().splitlines()) if r}
# first failing step's slowest request, all servers and rounds: separates Granian's ~30 s stalls from short stalls
mx = {s: [f["max_ms"] for k, c in C.items() if k.startswith(s + "|") for f in c["first_fail"]] for s in SERVERS}
A["first_fail_max_ms"] = {s: {"min": min(v), "max": max(v), "n": len(v)} for s, v in mx.items() if v}
(RES / "analysis.json").write_text(json.dumps(A, indent=1))

L = ["# Tables (generated by analyze.py; do not edit)", "", f"Rows: {len(rows)}, rounds: {A['rounds']}", "",
     "## Capacity (req/s, highest step with p99 <= 100 ms, 0 failed, < 1% dropped; median of rounds)", "",
     "| server | endpoint | capacity | rounds | p99 ms at 8k / 16k | first failing step |", "|---|---|---:|---|---|---|"]
for k, c in C.items():
    s, ep = k.split("|")
    ff = "; ".join(f"{f['rate']}: p99 {f['p99_ms']:.0f} ms, drop {f['dropped_pct']}%, k6 {f['k6_cpu_max_pct']}%{' LOADGEN' if f['loadgen_limited'] else ''}" for f in c["first_fail"]) or "none (top step passed)"
    L.append(f"| {s} | {ep} | {c['capacity_rps_median']} | {c['capacity_rps_rounds']} | {c['p99_ms_at']['8000']} / {c['p99_ms_at']['16000']} | {ff} |")
L += ["", "## SIGTERM with 50 x 5 s requests in flight (docker stop -t 10)", "",
      "| server | in-flight finished % | exit after s | requests during drain | ok during drain | drain failures (3 rounds) |", "|---|---|---|---|---|---|"]
for s, d in D.items():
    fails = ", ".join(f"{K6.get(k, k)} {v}" for k, v in d["drain_outcomes_total"].items() if k != "ok")
    L.append(f"| {s} | {d['slow_finished_pct']} | {d['exit_after_s']} | {d['drain_requests']} | {d['drain_ok']} | {fails} |")
L += ["", "## Rolling restart behind nginx (300 req/s, 15 s gap)", "", "| server | failed % | failed | kinds |", "|---|---|---|---|"]
for s, d in R.items():
    L.append(f"| {s} | {d['failed_pct']} | {d['failed']} | {d['failed_by_kind_total']} |")
L += ["", "## Memory (container MB)", "", "| server | idle | at 500 req/s /io | processes |", "|---|---|---|---|"]
for s, d in M.items():
    L.append(f"| {s} | {d['idle_mb']} | {d['load_mb']} | {d['processes']} |")
L += ["", "## Hypotheses", "", "```", json.dumps(H, indent=1), "```"]
(RES / "tables.md").write_text("\n".join(L) + "\n")
print(json.dumps(H, indent=1))
