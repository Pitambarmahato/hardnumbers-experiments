#!/usr/bin/env python3
"""results/runs.jsonl -> analysis.json + tables.md, and the hypotheses locked in docs/plan-llm-observability-overhead.md
(2026-12-13, amendment A1). Medians across repeats, (min-max) shown. Overhead = setup minus the baseline measured in the
same venv and repeat (amendment A1: openlit runs on openai 2.x). Outage/pause window = calls started 30-90 s."""
import json, statistics as st
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
SETUPS = {"phoenix-default": "phoenix", "phoenix-batch": "phoenix", "langfuse": "langfuse", "openlit": "openlit"}
WINDOW_CALLS = 60 * 20  # 30-90 s at 20 calls/s


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else None


def rng(xs):
    xs = [x for x in xs if x is not None]
    return [round(min(xs), 2), round(max(xs), 2)] if xs else None


def main():
    runs = [json.loads(l) for l in (HERE / "results" / "runs.jsonl").read_text().splitlines()]
    by = defaultdict(list)
    for r in runs:
        key = (f"baseline@{r['venv'].removeprefix('.venv-')}" if r["tool"] == "baseline" else r["tool"], r["scenario"])
        by[key].append(r)
    base = {(r["venv"].removeprefix(".venv-"), r["rep"]): r for r in runs if r["tool"] == "baseline"}
    out = {"n_runs": len(runs), "setups": {}}
    for s, g in SETUPS.items():
        x = {}
        steady = by[(s, "steady")]
        d50 = [r["p50_ms"] - base[(g, r["rep"])]["p50_ms"] for r in steady if (g, r["rep"]) in base]
        d99 = [r["p99_ms"] - base[(g, r["rep"])]["p99_ms"] for r in steady if (g, r["rep"]) in base]
        dcpu = [r["cpu_ms_per_call"] - base[(g, r["rep"])]["cpu_ms_per_call"] for r in steady if (g, r["rep"]) in base]
        x["steady"] = {"n": len(steady), "p50_ms": med([r["p50_ms"] for r in steady]), "p99_ms": med([r["p99_ms"] for r in steady]),
                       "added_p50_ms": med(d50), "added_p50_range": rng(d50), "added_p99_ms": med(d99), "added_p99_range": rng(d99),
                       "added_cpu_ms_per_call": med(dcpu), "lost": med([r["lost"] for r in steady]),
                       "stack_mem_median_mb": med([r.get("stack_mem_median_mb") for r in steady]),
                       "stack_mem_peak_mb": med([r.get("stack_mem_peak_mb") for r in steady]),
                       "stack_cpu_pct_median": med([r.get("stack_cpu_pct_median") for r in steady])}
        for sc in ("outage", "pause"):
            rs = by[(s, sc)]
            x[sc] = {"n": len(rs), "lost": med([r["lost"] for r in rs]), "lost_range": rng([r["lost"] for r in rs]),
                     "lost_share_of_window": med([r["lost"] / WINDOW_CALLS for r in rs]),
                     "window_p99_ms": med([r["window_30_90_p99_ms"] for r in rs]), "window_p99_range": rng([r["window_30_90_p99_ms"] for r in rs]),
                     "max_ms": med([r["max_ms"] for r in rs]), "errors": med([r["errors"] for r in rs]),
                     "wall_s": med([r.get("wall_s") for r in rs]), "flush_s": med([r.get("flush_s") for r in rs])}
        rs = by[(s, "kill")]
        x["kill"] = {"n": len(rs), "lost": med([r["lost"] for r in rs]), "lost_range": rng([r["lost"] for r in rs]),
                     "served": med([r["served"] for r in rs])}
        out["setups"][s] = x
    out["baselines"] = {k[0]: {"p50_ms": med([r["p50_ms"] for r in v]), "p99_ms": med([r["p99_ms"] for r in v]),
                               "cpu_ms_per_call": med([r["cpu_ms_per_call"] for r in v]), "n": len(v)}
                        for k, v in by.items() if k[0].startswith("baseline@")}
    S = out["setups"]
    if all(S[s][sc]["n"] for s in SETUPS for sc in ("steady", "outage", "pause", "kill")):
        bp99 = {g: out["baselines"][f"baseline@{g}"]["p99_ms"] for g in set(SETUPS.values())}
        h = {}
        h["H1_every_sdk_under_5ms_p50_and_15ms_p99"] = {s: [S[s]["steady"]["added_p50_ms"], S[s]["steady"]["added_p99_ms"]] for s in SETUPS}
        h["H1_every_sdk_under_5ms_p50_and_15ms_p99"]["held"] = all(S[s]["steady"]["added_p50_ms"] < 5 and S[s]["steady"]["added_p99_ms"] < 15 for s in SETUPS)
        rise = {s: S[s]["outage"]["window_p99_ms"] - bp99[SETUPS[s]] for s in SETUPS}
        share = {s: S[s]["outage"]["lost_share_of_window"] for s in SETUPS}
        h["H2_outage_latency_normal_and_50pct_lost"] = {"window_p99_rise_ms": rise, "lost_share": share,
            "held": all(rise[s] <= 50 and share[s] >= 0.5 for s in SETUPS)}
        h["H3_kill_loses_at_least_1"] = {s: S[s]["kill"]["lost"] for s in SETUPS}
        h["H3_kill_loses_at_least_1"]["held"] = all(S[s]["kill"]["lost"] >= 1 for s in SETUPS)
        prise = {s: S[s]["pause"]["window_p99_ms"] - bp99[SETUPS[s]] for s in SETUPS}
        h["H4_pause_p99_rise_at_most_50ms"] = {"rise_ms": prise, "held": all(v <= 50 for v in prise.values())}
        h["H5_helicone_proxy"] = "not tested (Helicone not set up; see plan)"
        lf, px = S["langfuse"]["steady"]["stack_mem_median_mb"], S["phoenix-batch"]["steady"]["stack_mem_median_mb"]
        h["H6_langfuse_mem_3x_phoenix"] = {"langfuse_mb": lf, "phoenix_mb": px, "ratio": round(lf / px, 2) if lf and px else None,
                                           "held": bool(lf and px and lf >= 3 * px)}
        h["headline_falsified"] = any(share[s] < 0.10 for s in SETUPS) or sum(rise[s] > 50 for s in SETUPS) > len(SETUPS) / 2
        out["hypotheses"] = h
    (HERE / "analysis.json").write_text(json.dumps(out, indent=1))
    L = ["| Setup | added p50 ms | added p99 ms | added CPU ms/call | backend memory MB | outage: lost (of ~1,200) | outage window p99 ms | pause window p99 ms | kill: lost |",
         "|---|---|---|---|---|---|---|---|---|"]
    for s in SETUPS:
        x = S[s]
        L.append(f"| {s} | {x['steady']['added_p50_ms']} | {x['steady']['added_p99_ms']} | {x['steady']['added_cpu_ms_per_call']} | "
                 f"{x['steady']['stack_mem_median_mb']} | {x['outage']['lost']} {x['outage']['lost_range']} | {x['outage']['window_p99_ms']} | "
                 f"{x['pause']['window_p99_ms']} | {x['kill']['lost']} {x['kill']['lost_range']} |")
    L += ["", "Baselines (same venv): " + ", ".join(f"{k} p50 {v['p50_ms']} / p99 {v['p99_ms']} ms (n={v['n']})" for k, v in out["baselines"].items())]
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    print(json.dumps(out.get("hypotheses"), indent=1))


if __name__ == "__main__":
    main()
