#!/usr/bin/env python3
"""Build every table and score H1-H5 exactly as locked in docs/plan-python-task-queues-fastapi.md (+ A1, A2).
Input: results/runs.jsonl. Output: results/analysis.json, results/tables.md. Usage: python3 analyze.py"""
import json, statistics as st
from pathlib import Path

HERE = Path(__file__).resolve().parent
rows = [json.loads(l) for l in (HERE / "results/runs.jsonl").read_text().splitlines() if l.strip()]
LIBS = ["celery", "dramatiq", "taskiq", "arq", "rq"]
med = lambda xs: round(st.median(xs), 3) if xs else None
rng = lambda xs: [round(min(xs), 3), round(max(xs), 3)] if xs else None


def pick(**kw):
    return [r for r in rows if all(r.get(k) == v for k, v in kw.items())]


A = {"n_rows": len(rows), "rounds": sorted({r["round"] for r in rows}), "versions": rows[0]["versions"] if rows else {}}

# throughput
tp = {}
for lib in LIBS:
    for job in ("io", "cpu"):
        for conf in ("default", f"{job}_matched"):
            rs = pick(test="throughput", lib=lib, job=job, config=conf)
            p99 = [r["jobs_per_s_p99"] for r in rs if r.get("jobs_per_s_p99")]
            allr = [r["jobs_per_s"] for r in rs if r.get("jobs_per_s")]
            tp[f"{lib}|{job}|{conf}"] = {"runs": len(rs), "jobs_per_s_p99": med(p99), "range": rng(p99), "jobs_per_s_all": med(allr),
                                         "tail_after_p99_max_s": max((r.get("tail_after_p99_s") or 0) for r in rs) if rs else None,
                                         "processes": sorted({r["processes"] for r in rs}), "threads": sorted({r["threads"] for r in rs}),
                                         "timed_out": sum(r["timed_out"] for r in rs), "duplicates": sum(r["duplicates"] for r in rs)}
A["throughput"] = tp

# crash
cr = {}
for lib, q in (("celery", "default"), ("celery", "safe"), ("celery", "safe_vt60"), ("rq", "default"), ("rq", "safe"),
               ("dramatiq", "default"), ("arq", "default"), ("taskiq", "default"), ("taskiq", "list")):
    rs = pick(test="crash", lib=lib, config=q)
    ext = [r for r in rs if "extended_to_s" in r]
    cr[f"{lib}|{q}"] = {"runs": len(rs), "in_flight": [r["in_flight_at_kill"] for r in rs],
                        "lost_in_120s": [r["lost_in_window"] for r in rs], "lost_pct_median": med([r["lost_pct"] for r in rs if r["lost_pct"] is not None]),
                        "back_in_120s": [r["back_in_window"] for r in rs], "not_started_not_done_120s": [r["never_started_not_done"] for r in rs],
                        "ran_twice": [r["ran_twice"] for r in rs], "started_twice": [r["started_twice"] for r in rs],
                        "extended": [{k: r.get(k) for k in ("in_flight_at_kill", "back_by_extended", "lost_by_extended", "last_back_extended_s",
                                                            "completed_total_extended", "ran_twice_extended")} for r in ext]}
A["crash"] = cr

# api + BackgroundTasks
ap = {}
for lib in LIBS:
    for rate in (100, 500):
        rs = pick(test="api", lib=lib, rate=rate)
        ap[f"{lib}|{rate}"] = {"runs": len(rs), "p50_ms": med([r["p50_ms"] for r in rs]), "p99_ms": med([r["p99_ms"] for r in rs]),
                               "p99_range": rng([r["p99_ms"] for r in rs]), "max_ms": max((r["max_ms"] for r in rs), default=None),
                               "failed": sum((r["failed_rate"] or 0) > 0 for r in rs), "dropped": sum(r["dropped"] or 0 for r in rs)}
for bg in ("none", "io", "cpu"):
    rs = pick(test="bg", job=bg)
    ap[f"bg|{bg}"] = {"runs": len(rs), "health_p50_ms": med([r["health_p50_ms"] for r in rs]), "health_p99_ms": med([r["health_p99_ms"] for r in rs]),
                      "health_p99_range": rng([r["health_p99_ms"] for r in rs]), "bg_p99_ms": med([r["p99_ms"] for r in rs if r["p99_ms"]]),
                      "dropped": sum(r["dropped"] or 0 for r in rs)}
A["api"] = ap


# hypotheses, exactly as locked
def ratio(a, b): return round(a / b, 2) if a and b else None


H = {}
lost = {lib: cr[f"{lib}|default"]["lost_pct_median"] for lib in LIBS}
k = sum(1 for v in lost.values() if v is not None and v >= 1)
H["H1"] = {"lost_pct_median_by_lib": lost, "libs_losing_ge_1pct": k, "verdict": "held" if k >= 3 else "falsified"}
cs = pick(test="crash", lib="celery", config="safe")
back_pct = med([100 * r["back_in_window"] / r["in_flight_at_kill"] for r in cs if r["in_flight_at_kill"]])
H["H2"] = {"celery_safe_back_within_120s_pct_median": back_pct,
           "verdict": None if back_pct is None else ("held" if back_pct < 10 else "falsified" if back_pct >= 90 else "inconclusive")}
r3 = ratio(ap["celery|500"]["p99_ms"], ap["taskiq|500"]["p99_ms"])
H["H3"] = {"celery_over_taskiq_p99_at_500": r3, "verdict": None if r3 is None else ("held" if r3 >= 3 else "falsified" if r3 < 1.5 else "inconclusive")}
d4 = ratio(tp["taskiq|io|default"]["jobs_per_s_p99"], tp["celery|io|default"]["jobs_per_s_p99"])
m4 = ratio(tp["taskiq|io|io_matched"]["jobs_per_s_p99"], tp["celery|io|io_matched"]["jobs_per_s_p99"])
H["H4"] = {"default_ratio": d4, "matched_ratio": m4,
           "verdict": None if None in (d4, m4) else ("falsified" if d4 < 5 or m4 >= 2 else "held")}
c = tp["celery|cpu|default"]["jobs_per_s_p99"]
t5, a5 = ratio(tp["taskiq|cpu|default"]["jobs_per_s_p99"], c), ratio(tp["arq|cpu|default"]["jobs_per_s_p99"], c)
H["H5"] = {"taskiq_over_celery": t5, "arq_over_celery": a5,
           "verdict": None if None in (t5, a5) else ("falsified" if t5 > 0.8 or a5 > 0.8 else "held" if t5 <= 0.6 and a5 <= 0.6 else "inconclusive")}
A["hypotheses"] = H

(HERE / "results/analysis.json").write_text(json.dumps(A, indent=1))

# tables.md
L = ["# Tables (generated by analyze.py; do not edit)", "", f"Rows: {len(rows)}, rounds: {A['rounds']}", "",
     "## Throughput (jobs/s over first 99%, median of rounds)", "", "| lib | job | config | jobs/s p99 | range | jobs/s all | worst tail s | procs |", "|---|---|---|---:|---|---:|---:|---|"]
for key, v in tp.items():
    lib, job, conf = key.split("|")
    L.append(f"| {lib} | {job} | {conf} | {v['jobs_per_s_p99']} | {v['range']} | {v['jobs_per_s_all']} | {v['tail_after_p99_max_s']} | {v['processes']} |")
L += ["", "## Crash (kill -9 1 s after first job start, 120 s window)", "", "| lib|config | in flight | lost 120 s | back 120 s | unstarted not done | ran twice | extended (round 1) |", "|---|---|---|---|---|---|---|"]
for key, v in cr.items():
    L.append(f"| {key} | {v['in_flight']} | {v['lost_in_120s']} | {v['back_in_120s']} | {v['not_started_not_done_120s']} | {v['ran_twice']} | {v['extended']} |")
L += ["", "## API (k6 30 s measured, worker stopped)", "", "| cell | p50 ms | p99 ms | p99 range | max ms | failed runs | dropped |", "|---|---:|---:|---|---:|---:|---:|"]
for key, v in ap.items():
    if key.startswith("bg|"):
        continue
    L.append(f"| {key} | {v['p50_ms']} | {v['p99_ms']} | {v['p99_range']} | {v['max_ms']} | {v['failed']} | {v['dropped']} |")
L += ["", "## BackgroundTasks: /health at 20 req/s while bg jobs arrive at 50 req/s", "", "| bg job | health p50 ms | health p99 ms | range | bg endpoint p99 ms |", "|---|---:|---:|---|---:|"]
for bg in ("none", "io", "cpu"):
    v = ap[f"bg|{bg}"]
    L.append(f"| {bg} | {v['health_p50_ms']} | {v['health_p99_ms']} | {v['health_p99_range']} | {v['bg_p99_ms']} |")
L += ["", "## Hypotheses", "", "```", json.dumps(H, indent=1), "```"]
(HERE / "results/tables.md").write_text("\n".join(L) + "\n")
print(json.dumps(H, indent=1))
