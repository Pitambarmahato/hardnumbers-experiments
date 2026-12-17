#!/usr/bin/env python3
"""Build every table and hypothesis score from results/runs.jsonl.

  python3 analyze.py            # writes results/analysis.json and results/tables.md
  python3 analyze.py selftest   # checks the scoring helpers on toy data

Scoring follows docs/plan-fastapi-vs-fastify-llm-streaming.md (H1-H5, locked
2026-12-16) exactly; where the wording needs an interpretation it is stated in
the output next to the verdict.
"""
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
FW = ("fastapi", "fastify")
TR = ("sse", "ws")


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def capacity(cells):
    """cells: {n: passed}. Pre-registered capacity = highest passing step.
    Also returns the first failing step (a stricter reading) for transparency."""
    passed = [n for n, ok in cells.items() if ok]
    failed = sorted(n for n, ok in cells.items() if not ok)
    return (max(passed) if passed else 0), (failed[0] if failed else None)


def slope(points):
    """Least-squares slope of y on x. points: [(x, y)]."""
    if len(points) < 2:
        return None
    mx = st.mean(p[0] for p in points)
    my = st.mean(p[1] for p in points)
    den = sum((p[0] - mx) ** 2 for p in points)
    return sum((p[0] - mx) * (p[1] - my) for p in points) / den if den else None


def load_rows():
    rows = [json.loads(l) for l in (RES / "runs.jsonl").read_text().splitlines() if l.strip()]
    return [r for r in rows if r["kind"] == "load"], [r for r in rows if r["kind"] == "disconnect"]


def analyze():
    load, disc = load_rows()
    rounds = sorted({r["round"] for r in load})
    by = {(r["fw"], r["transport"], r["n"], r["round"]): r for r in load}

    # capacity per framework/transport/round
    cap = {}
    for fw in FW:
        for tr in TR:
            per = {}
            for rnd in rounds:
                cells = {k[2]: v["passed"] for k, v in by.items() if k[0] == fw and k[1] == tr and k[3] == rnd}
                if cells:
                    hp, ff = capacity(cells)
                    per[rnd] = {"highest_pass": hp, "first_fail": ff}
            cap[(fw, tr)] = {"rounds": per,
                             "median_highest_pass": med([v["highest_pass"] for v in per.values()]),
                             "median_first_fail": med([v["first_fail"] for v in per.values()])}

    # per-step medians across rounds
    steps = defaultdict(dict)
    for (fw, tr, n, rnd), r in by.items():
        steps[(fw, tr, n)][rnd] = r
    step_tab = {}
    for (fw, tr, n), per in sorted(steps.items()):
        s = [x["summary"] for x in per.values()]
        srv = [x["resources"].get(fw if fw != "direct" else "fake", {}) for x in per.values()]
        step_tab[(fw, tr, n)] = {
            "rounds": len(per), "passed": sum(x["passed"] for x in per.values()),
            "ttft_p50_ms": med([x["ttft_p50_ms"] for x in s]), "ttft_p99_ms": med([x["ttft_p99_ms"] for x in s]),
            "ttft_p99_range": [min(x["ttft_p99_ms"] for x in s), max(x["ttft_p99_ms"] for x in s)],
            "gap_p99_ms": med([x["gap_p99_ms"] for x in s]), "delivered": med([x["delivered"] for x in s]),
            "errors": med([x["errors"] for x in s]),
            "cpu_med": med([x.get("cpu_med") for x in srv]), "mem_med_mb": med([x.get("mem_med_mb") for x in srv]),
            "swap_growth_mb_max": max(x["swap_after_mb"] - x["swap_before_mb"] for x in per.values()),
        }

    out = {"rounds": rounds, "n_load_cells": len(load), "n_disconnect_cells": len(disc),
           "baseline_failures": [r["key"] for r in load if r["fw"] == "direct" and not r["passed"]],
           "capacity": {f"{fw}|{tr}": v for (fw, tr), v in cap.items()},
           "steps": {f"{fw}|{tr}|{n}": v for (fw, tr, n), v in step_tab.items()}}
    H = {}

    # H1: Fastify SSE capacity >= 2x FastAPI SSE (medians of highest passing step)
    a, b = cap[("fastapi", "sse")]["median_highest_pass"], cap[("fastify", "sse")]["median_highest_pass"]
    r1 = b / a if a else None
    a2, b2 = cap[("fastapi", "sse")]["median_first_fail"], cap[("fastify", "sse")]["median_first_fail"]
    H["H1"] = {"fastapi_sse_capacity": a, "fastify_sse_capacity": b, "ratio": r1,
               "ratio_by_first_fail": (b2 / a2) if a2 and b2 else None,
               "verdict": "held" if r1 is not None and r1 >= 2.0 else "falsified",
               "rule": "falsified if Fastify/FastAPI SSE capacity ratio < 2.0 (capacity = highest passing step, median of rounds)"}

    # H2: below FastAPI SSE capacity, median TTFT gap < 5 ms (held), > 10 ms (falsified), else inconclusive.
    # Steps compared: N < FastAPI SSE median capacity where both frameworks passed in that round.
    gaps = []
    for n in sorted({k[2] for k in by if k[0] == "fastapi" and k[1] == "sse"}):
        if a is None or n >= a:
            continue
        per = []
        for rnd in rounds:
            x, y = by.get(("fastapi", "sse", n, rnd)), by.get(("fastify", "sse", n, rnd))
            if x and y and x["passed"] and y["passed"]:
                per.append(x["summary"]["ttft_p50_ms"] - y["summary"]["ttft_p50_ms"])
        if per:
            gaps.append({"n": n, "fastapi_minus_fastify_ms": med(per), "rounds": len(per)})
    worst = max((abs(g["fastapi_minus_fastify_ms"]) for g in gaps), default=None)
    H["H2"] = {"steps": gaps, "max_abs_gap_ms": worst,
               "verdict": None if worst is None else ("held" if worst < 5 else "falsified" if worst > 10 else "inconclusive"),
               "rule": "median TTFT p50 gap at every step below FastAPI's SSE capacity: <5 ms held, >10 ms falsified"}

    # H3: disconnect. Per framework/transport: streams pooled over rounds.
    d = {}
    for fw in FW:
        for tr in TR:
            cells = [r for r in disc if r["fw"] == fw and r["transport"] == tr]
            pairs = [p for r in cells for p in r["pair_rows"]]
            if not pairs:
                continue
            lag = [p["upstream_end_after_close_s"] for p in pairs]
            d[f"{fw}|{tr}"] = {
                "cells": len(cells), "streams": len(pairs),
                "upstream_stop_after_close_median_s": med(lag),
                "share_upstream_over_1s": sum(1 for x in lag if x > 1) / len(lag),
                "streams_upstream_over_1s": sum(1 for x in lag if x > 1),
                "streams_completed_anyway": sum(1 for p in pairs if not p["upstream_canceled"]),
                "extra_chunks_median": med([p["extra_chunks"] for p in pairs]),
                "extra_chunks_total": sum(max(0, p["extra_chunks"]) for p in pairs),
                "per_round_completed_anyway": [r["upstream_completed"] for r in cells]}
    def stops(k):  # typical stream: upstream stops within 1 s of the hang-up
        return d[k]["upstream_stop_after_close_median_s"] <= 1.0
    fa_ok = all(stops(f"fastapi|{t}") for t in TR if f"fastapi|{t}" in d)
    fy_leaks = all(not stops(f"fastify|{t}") for t in TR if f"fastify|{t}" in d)
    H["H3"] = {"by_setup": d, "fastapi_stops_within_1s": fa_ok, "fastify_keeps_pulling": fy_leaks,
               "verdict": "held" if fa_ok and fy_leaks else "falsified",
               "rule": "falsified if FastAPI's upstream keeps sending >1 s after disconnect or Fastify's stops within 1 s",
               "interpretation": "scored on the median stream per framework (both transports); streams that ran on past 1 s are counted and reported separately"}

    # H4: memory per open stream = slope of server memory vs N over steps both frameworks passed (SSE), per round
    sl = {fw: [] for fw in FW}
    for rnd in rounds:
        ns = [n for n in sorted({k[2] for k in by}) if all(
            by.get((fw, "sse", n, rnd), {}).get("passed") for fw in FW)]
        for fw in FW:
            pts = [(n, by[(fw, "sse", n, rnd)]["resources"][fw]["mem_med_mb"]) for n in ns
                   if fw in by[(fw, "sse", n, rnd)]["resources"]]
            s = slope(pts)
            if s is not None:
                sl[fw].append(s * 1000)
    mfa, mfy = med(sl["fastapi"]), med(sl["fastify"])
    H["H4"] = {"fastapi_mb_per_1000_streams": mfa, "fastify_mb_per_1000_streams": mfy,
               "per_round": sl, "ratio": (mfa / mfy) if mfa and mfy else None,
               "verdict": "held" if mfa and mfy and mfa / mfy >= 2.0 else "falsified",
               "rule": "slope of container memory (docker stats, median during hold) vs N over SSE steps both passed; falsified if FastAPI/Fastify < 2.0",
               "note": "docker stats memory = cgroup usage, includes page cache; slope removes the fixed baseline"}

    # H5: WS within +/-20% of SSE capacity for each framework
    h5 = {}
    for fw in FW:
        s_, w_ = cap[(fw, "sse")]["median_highest_pass"], cap[(fw, "ws")]["median_highest_pass"]
        h5[fw] = {"sse": s_, "ws": w_, "ws_over_sse": (w_ / s_) if s_ else None}
    H["H5"] = {**h5, "verdict": "held" if all(v["ws_over_sse"] and abs(v["ws_over_sse"] - 1) <= 0.20 for v in h5.values())
               else "falsified", "rule": "falsified if |WS/SSE - 1| > 0.20 for either framework"}

    # added delay over the no-framework baseline at the same N and round (TTFT p50)
    added = {}
    for fw in FW:
        for tr in TR:
            for n in sorted({k[2] for k in by}):
                per = []
                for rnd in rounds:
                    x, base = by.get((fw, tr, n, rnd)), by.get(("direct", "upstream", n, rnd))
                    if x and base and x["passed"]:
                        per.append(x["summary"]["ttft_p50_ms"] - base["summary"]["ttft_p50_ms"])
                if per:
                    added[f"{fw}|{tr}|{n}"] = med(per)
    out["added_ttft_p50_ms_vs_direct"] = added

    # Follow-up check after the locked run: Fastify WS route + AbortController on socket close.
    fu = RES / "followup.jsonl"
    if fu.exists():
        cells = [json.loads(l) for l in fu.read_text().splitlines() if l.strip()]
        pairs = [p for r in cells for p in r["pair_rows"]]
        lag = [p["upstream_end_after_close_s"] for p in pairs]
        out["followup_fastify_ws_abort"] = {
            "cells": len(cells), "streams": len(pairs),
            "upstream_stop_after_close_median_s": med(lag), "upstream_stop_after_close_max_s": max(lag),
            "streams_completed_anyway": sum(1 for p in pairs if not p["upstream_canceled"]),
            "extra_chunks_max": max(p["extra_chunks"] for p in pairs),
            "extra_chunks_total": sum(max(0, p["extra_chunks"]) for p in pairs)}
    out["hypotheses"] = H
    return out


def tables(o):
    L = ["# Results tables (generated by analyze.py; do not edit by hand)", ""]
    L += ["## Capacity (highest passing step; pass = TTFT p99 <= 500 ms, delivered >= 99%, 0 errors)", "",
          "| Setup | " + " | ".join(f"R{r}" for r in o["rounds"]) + " | Median | First fail (median) |",
          "|---|" + "---|" * len(o["rounds"]) + "---|---|"]
    for k, v in o["capacity"].items():
        cells = [f'{v["rounds"].get(r, v["rounds"].get(str(r), {})).get("highest_pass", "-")}' for r in o["rounds"]]
        L.append(f'| {k} | ' + " | ".join(cells) + f' | {v["median_highest_pass"]} | {v["median_first_fail"]} |')
    L += ["", "## Per step (medians of rounds)", "",
          "| Setup | N | Passed | TTFT p50 ms | TTFT p99 ms (range) | Gap p99 ms | Delivered | Errors | CPU % | Mem MB |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in o["steps"].items():
        fw, tr, n = k.split("|")
        L.append(f'| {fw} {tr} | {n} | {v["passed"]}/{v["rounds"]} | {v["ttft_p50_ms"]:.1f} | {v["ttft_p99_ms"]:.1f} '
                 f'({v["ttft_p99_range"][0]:.0f}-{v["ttft_p99_range"][1]:.0f}) | {v["gap_p99_ms"]:.1f} | '
                 f'{v["delivered"]:.4f} | {v["errors"]:g} | {v["cpu_med"] or 0:.0f} | {v["mem_med_mb"] or 0:.0f} |')
    L += ["", "## Disconnect test (client hangs up 2 s after first token; streams pooled over rounds)", "",
          "| Setup | Streams | Upstream stop after hang-up (median s) | Streams > 1 s | Ran to the end anyway | Extra chunks (median / total) |",
          "|---|---|---|---|---|---|"]
    for k, v in o["hypotheses"]["H3"]["by_setup"].items():
        L.append(f'| {k} | {v["streams"]} | {v["upstream_stop_after_close_median_s"]:.3f} | {v["streams_upstream_over_1s"]} | '
                 f'{v["streams_completed_anyway"]} | {v["extra_chunks_median"]:g} / {v["extra_chunks_total"]} |')
    L += ["", "## Hypotheses", ""]
    for h, v in o["hypotheses"].items():
        extra = {k: x for k, x in v.items() if k not in ("by_setup", "steps", "rule", "verdict", "per_round", "interpretation", "note")}
        L.append(f'- **{h}: {v["verdict"]}**. Rule: {v["rule"]}. {json.dumps(extra)}')
    if "followup_fastify_ws_abort" in o:
        L += ["", "## Follow-up (not pre-registered): Fastify WS + AbortController", "", json.dumps(o["followup_fastify_ws_abort"])]
    L += ["", f'Baseline (no framework) failures: {o["baseline_failures"] or "none"}', ""]
    return "\n".join(L)


def selftest():
    assert capacity({100: True, 200: True, 300: False, 400: False}) == (200, 300)
    assert capacity({100: True, 500: False, 600: True, 800: False}) == (600, 500)
    assert capacity({100: False}) == (0, 100)
    assert abs(slope([(0, 1), (1, 3), (2, 5)]) - 2) < 1e-12
    assert slope([(1, 1)]) is None
    assert med([None, 1, 3]) == 2
    print("selftest PASS")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        selftest()
    else:
        o = analyze()
        (RES / "analysis.json").write_text(json.dumps(o, indent=2, default=str))
        (RES / "tables.md").write_text(tables(o))
        print(tables(o))
