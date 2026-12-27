#!/usr/bin/env python3
"""Build results/analysis.json and results/tables.md from results/runs.jsonl (or a file given as argv[1]).
Scores H1-H5 exactly as locked in the plan (2026-12-26)."""
import json
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).parent
RES = HERE / "results"
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else RES / "runs.jsonl"
rows = [json.loads(l) for l in SRC.read_text().splitlines() if l.strip()]
P = ("nginx", "caddy", "traefik")
# k6 error codes: grafana.com/docs/k6/latest/javascript-api/error-codes/
K6 = {"err_1050": "request timeout", "err_1211": "dial timeout", "err_1212": "connection refused",
      "err_1213": "dial unknown error", "err_1220": "connection reset by peer", "err_1000": "generic error",
      "http_502": "HTTP 502", "http_503": "HTTP 503", "http_504": "HTTP 504"}
by = lambda t, p: sorted((r for r in rows if r["test"] == t and r["proxy"] == p), key=lambda r: r["round"])
med = lambda xs: st.median(xs) if xs else None


def total(dicts):
    out = {}
    for d in dicts:
        for k, v in d.items():
            out[k] = out.get(k, 0) + v
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


A = {"n_rows": len(rows), "rounds": sorted({r["round"] for r in rows}), "versions": rows[0]["versions"], "k6_codes": K6}
for p in P:
    rl, inf, rs, tp, mm = by("reload", p), by("inflight", p), by("restart", p), by("throughput", p), by("memory", p)
    A.setdefault("reload", {})[p] = {"runs": len(rl), "failed_pct": [r["failed_pct"] for r in rl], "failed": [r["failed"] for r in rl],
                                     "requests": [r["requests"] for r in rl], "reloads_live": [r["reloads_live"] for r in rl],
                                     "outcomes_total": total(r["outcomes"] for r in rl),
                                     "live_after_s": [e["live_after_s"] for r in rl for e in r["reloads"]]}
    A.setdefault("inflight", {})[p] = {"runs": len(inf), "in_flight": [r["slow_in_flight_at_reload"] for r in inf],
                                       "finished_pct": [r["in_flight_finished_pct"] for r in inf],
                                       "slow_outcomes_total": total(r["slow_outcomes"] for r in inf),
                                       "get_outcomes_total": total(r["get_outcomes"] for r in inf)}
    A.setdefault("restart", {})[p] = {"runs": len(rs), "failed_pct": [r["failed_pct"] for r in rs], "failed": [r["failed"] for r in rs],
                                      "requests": [r["requests"] for r in rs], "outcomes_total": total(r["outcomes"] for r in rs),
                                      "failed_outside_restart": [r["failed_outside_restart"] for r in rs],
                                      "fail_window_s": [[r["first_fail_after_stop_s"], r["last_fail_after_stop_s"]] for r in rs],
                                      "stop_took_s": [r["events"]["stop_took_s"] for r in rs]}
    A.setdefault("throughput", {})[p] = {"runs": len(tp), "rps": [r["rps"] for r in tp], "rps_median": med([r["rps"] for r in tp]),
                                         "p99_ms": [r["p99_ms"] for r in tp], "failed_rate": [r["failed_rate"] for r in tp],
                                         "proxy_cpu_max_pct": [r["proxy_cpu_max_pct"] for r in tp],
                                         "k6_cpu_max_pct": [r["k6_cpu_max_pct"] for r in tp],
                                         "loadgen_limited": [r["loadgen_limited"] for r in tp]}
    A.setdefault("memory", {})[p] = {"runs": len(mm), "idle_mb": [r["idle_mb"] for r in mm], "held_mb": [r["held_mb"] for r in mm],
                                     "idle_mb_median": med([r["idle_mb"] for r in mm]), "held_mb_median": med([r["held_mb"] for r in mm]),
                                     "established_tcp": [r["established_tcp_in_proxy"] for r in mm]}

R, I, S, T, M = A["reload"], A["inflight"], A["restart"], A["throughput"], A["memory"]
H = {}
# H1: Traefik 0 failed; Nginx and Caddy each > 0 but <= 0.1%. Falsified if Nginx and Caddy both fail 0 in every round, or any > 1%.
worst = {p: max(R[p]["failed_pct"]) for p in P}
nc_zero = all(f == 0 for p in ("nginx", "caddy") for f in R[p]["failed"])
if nc_zero or max(worst.values()) > 1:
    v1 = "falsified"
elif all(f == 0 for f in R["traefik"]["failed"]) and all(0 < x <= 0.1 for p in ("nginx", "caddy") for x in R[p]["failed_pct"]):
    v1 = "held"
else:
    v1 = "inconclusive"
H["H1"] = {"failed_pct_by_round": {p: R[p]["failed_pct"] for p in P}, "verdict": v1}
# H2: all three finish 100% of in-flight; falsified if any < 95%.
lo = {p: min(I[p]["finished_pct"]) for p in P}
H["H2"] = {"min_finished_pct": lo, "verdict": "falsified" if min(lo.values()) < 95 else "held" if min(lo.values()) == 100 else "inconclusive"}
# H3: Nginx < 0.1%; Caddy and Traefik each >= 1%. Falsified if Nginx >= 1%, or Caddy or Traefik < 0.1%. (median of rounds)
m3 = {p: med(S[p]["failed_pct"]) for p in P}
if m3["nginx"] >= 1 or m3["caddy"] < 0.1 or m3["traefik"] < 0.1:
    v3 = "falsified"
elif m3["nginx"] < 0.1 and m3["caddy"] >= 1 and m3["traefik"] >= 1:
    v3 = "held"
else:
    v3 = "inconclusive"
H["H3"] = {"failed_pct_median": m3, "verdict": v3}
# H4: Nginx >= 1.3x Caddy and >= 1.3x Traefik; falsified if < 1.1x against either. (median rps)
r4 = {p: T["nginx"]["rps_median"] / T[p]["rps_median"] for p in ("caddy", "traefik")}
H["H4"] = {"nginx_over": {k: round(v, 3) for k, v in r4.items()},
           "verdict": "falsified" if min(r4.values()) < 1.1 else "held" if min(r4.values()) >= 1.3 else "inconclusive"}
# H5: Caddy and Traefik each >= 5x Nginx memory with 1,000 open connections; falsified if either < 2x. (median held MB)
r5 = {p: M[p]["held_mb_median"] / M["nginx"]["held_mb_median"] for p in ("caddy", "traefik")}
H["H5"] = {"over_nginx_held": {k: round(v, 2) for k, v in r5.items()},
           "verdict": "falsified" if min(r5.values()) < 2 else "held" if min(r5.values()) >= 5 else "inconclusive"}
A["hypotheses"] = H
out = RES / ("analysis.json" if SRC.name == "runs.jsonl" else SRC.stem + "_analysis.json")
out.write_text(json.dumps(A, indent=1))

name = lambda o: ", ".join(f"{K6.get(k, k)} {v}" for k, v in o.items() if k != "ok") or "none"
L = ["# Tables (generated by analyze.py; do not edit)", "", f"Rows: {len(rows)}, rounds: {A['rounds']}", "",
     "## Reload (5 reloads, 2,000 req/s, 60 s)", "", "| proxy | failed % per round | failed | failures (all rounds) | new config live after s |", "|---|---|---|---|---|"]
for p in P:
    L.append(f"| {p} | {R[p]['failed_pct']} | {R[p]['failed']} | {name(R[p]['outcomes_total'])} | {min(R[p]['live_after_s'] or [0])}-{max(R[p]['live_after_s'] or [0])} |")
L += ["", "## In-flight 5 s requests across one reload", "", "| proxy | in flight | finished % | slow outcomes | steady GET outcomes |", "|---|---|---|---|---|"]
for p in P:
    L.append(f"| {p} | {I[p]['in_flight']} | {I[p]['finished_pct']} | {I[p]['slow_outcomes_total']} | {I[p]['get_outcomes_total']} |")
L += ["", "## Backend restart (1,000 req/s GET, be1 stopped at 10 s, started at 30 s)", "",
      "| proxy | failed % per round | failed | kinds | fail window after stop (s) | docker stop took s |", "|---|---|---|---|---|---|"]
for p in P:
    L.append(f"| {p} | {S[p]['failed_pct']} | {S[p]['failed']} | {name(S[p]['outcomes_total'])} | {S[p]['fail_window_s']} | {S[p]['stop_took_s']} |")
L += ["", "## Throughput (200 clients, closed loop, 30 s)", "", "| proxy | req/s per round | median | p99 ms | proxy CPU % | k6 CPU % |", "|---|---|---|---|---|---|"]
for p in P:
    L.append(f"| {p} | {T[p]['rps']} | {T[p]['rps_median']} | {[round(x, 1) for x in T[p]['p99_ms']]} | {T[p]['proxy_cpu_max_pct']} | {T[p]['k6_cpu_max_pct']} |")
L += ["", "## Memory (MB)", "", "| proxy | idle | 1,000 open connections | established TCP in proxy |", "|---|---|---|---|"]
for p in P:
    L.append(f"| {p} | {M[p]['idle_mb']} | {M[p]['held_mb']} | {M[p]['established_tcp']} |")
L += ["", "## Hypotheses", "", "```", json.dumps(H, indent=1), "```"]
(RES / ("tables.md" if SRC.name == "runs.jsonl" else SRC.stem + "_tables.md")).write_text("\n".join(L) + "\n")
print(json.dumps(H, indent=1))
