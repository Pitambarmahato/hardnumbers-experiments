#!/usr/bin/env python3
"""Aggregate results/<variant>_r<rep>.json (full run, amendment A1: 5 repeats) into analysis.json and tables.md and
judge the hypotheses locked in docs/kw-sd-unique-id-primary-keys.md. Medians across repeats; min-max shown for spread.
Window throughput = rows in the window / seconds spent in it (not a mean of per-step rates)."""
import json, re, statistics as st
from pathlib import Path

HERE = Path(__file__).parent
VARIANTS = ("uuidv4", "uuidv7", "bigint", "snowflake")
BUFFERS = 128 * 2**20  # shared_buffers, checked against each run's recorded setting below
SWAP_LIMIT = 10_000  # amendment A4: runs above this are kept; hypotheses are re-judged without them (sensitivity)


def load():
    runs = {v: [] for v in VARIANTS}
    for f in sorted((HERE / "results").glob("*_r[0-9].json")):
        v = re.match(r"(.+)_r\d\.json$", f.name).group(1)
        d = json.loads(f.read_text())
        assert d["versions"]["shared_buffers"] == "128MB", f
        runs[v].append(d)
    return runs


def window_rate(run, keep):
    steps = [s for s in run["s1"] if keep(s)]
    return sum(1_000_000 for _ in steps) / sum(s["seconds"] for s in steps) if steps else None


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def spread(xs):
    return [round(min(xs)), round(max(xs))] if xs else None


def analyse(runs):
    n = {v: len(r) for v, r in runs.items()}
    # the v4 index size decides the windows, per repeat (sizes are near-identical across repeats)
    v4_idx = {s["rows"]: s["idx_bytes"] for s in runs["uuidv4"][0]["s1"]}
    cached = lambda s: v4_idx[s["rows"]] < BUFFERS
    big = lambda s: v4_idx[s["rows"]] >= 4 * BUFFERS
    last5 = lambda s: s["rows"] > 15_000_000
    out = {"repeats": n, "windows": {"cached_rows_M": [r // 10**6 for r, b in v4_idx.items() if b < BUFFERS],
                                     "big_rows_M": [r // 10**6 for r, b in v4_idx.items() if b >= 4 * BUFFERS]}, "variants": {}}
    for v, rs in runs.items():
        cached_r = [window_rate(r, cached) for r in rs]
        big_r = [window_rate(r, big) for r in rs]
        wal_last5 = [sum(s["wal_bytes_per_row"] for s in r["s1"] if last5(s)) / 5 for r in rs]
        # exact FPI share from S4 (pg_walinspect, amendment A2); runs without S4 (repeat 0) are skipped here
        s4 = [r["s4_wal_sample"] for r in rs if "fpi_share" in r.get("s4_wal_sample", {})]
        per_step = {}
        for r in rs:
            for s in r["s1"]:
                per_step.setdefault(s["rows"] // 10**6, []).append(s["rows_per_s"])
        out["variants"][v] = {
            "s1_total_seconds": {"median": med([r["s1_total_seconds"] for r in rs]), "range": spread([r["s1_total_seconds"] for r in rs])},
            "rows_per_s_cached": {"median": med(cached_r), "range": spread(cached_r)},
            "rows_per_s_big": {"median": med(big_r), "range": spread(big_r)},
            "rows_per_s_overall": med([20_000_000 / r["s1_total_seconds"] for r in rs]),
            "rows_per_s_by_step_median": {k: round(med(x)) for k, x in sorted(per_step.items())},
            "final_idx_mb": round(med([r["s1"][-1]["idx_bytes"] for r in rs]) / 2**20, 1),
            "final_heap_mb": round(med([r["s1"][-1]["heap_bytes"] for r in rs]) / 2**20, 1),
            "wal_bytes_per_row_16_20M": {"median": round(med(wal_last5), 1), "range": spread(wal_last5)},
            "s4_fpi_share": {"median": med([x["fpi_share"] for x in s4]), "n": len(s4)},
            "s4_wal_bytes_per_row": med([x["wal_bytes_per_row"] for x in s4]),
            "s2a_fresh_inserts_per_s": {"median": med([r["s2a_fresh"]["inserts_per_s"] for r in rs]),
                                        "range": spread([r["s2a_fresh"]["inserts_per_s"] for r in rs])},
            "s2a_p99_ms": med([r["s2a_fresh"]["p99_ms"] for r in rs]),
            "s2b_big_inserts_per_s": {"median": med([r["s2b_big"]["inserts_per_s"] for r in rs]),
                                      "range": spread([r["s2b_big"]["inserts_per_s"] for r in rs])},
            "s2b_p99_ms": med([r["s2b_big"]["p99_ms"] for r in rs]),
            "s3_lookups_per_s": {"median": med([r["s3"]["lookups_per_s"] for r in rs]), "range": spread([r["s3"]["lookups_per_s"] for r in rs])},
            "s3_idx_blks_read": med([r["s3"]["idx_blks_read"] for r in rs]),
            "versions": rs[0]["versions"] if rs else None,
        }
    V = out["variants"]
    if all(n[v] for v in VARIANTS):
        r = lambda a, b, k: V[a][k]["median"] / V[b][k]["median"]
        steps = V["uuidv7"]["rows_per_s_by_step_median"]
        v7_vs_bigint_min = min(steps[k] / V["bigint"]["rows_per_s_by_step_median"][k] for k in steps)
        idx_ratio_7_big = V["uuidv7"]["final_idx_mb"] / V["bigint"]["final_idx_mb"]
        h = {
            "H1_v4_within_20pct_of_v7_while_cached": {"ratio_v4_v7": round(r("uuidv4", "uuidv7", "rows_per_s_cached"), 3)},
            "H2_v4_at_most_half_of_v7_past_4x_buffers": {"ratio_v4_v7": round(r("uuidv4", "uuidv7", "rows_per_s_big"), 3)},
            "H3_v4_wal_3x_v7_mostly_fpi": {"ratio": round(r("uuidv4", "uuidv7", "wal_bytes_per_row_16_20M"), 2),
                                           "v4_fpi_share_s4": V["uuidv4"]["s4_fpi_share"]},
            "H4_v4_index_30pct_larger": {"ratio": round(V["uuidv4"]["final_idx_mb"] / V["uuidv7"]["final_idx_mb"], 3)},
            "H5_v7_within_25pct_of_bigint_every_step_and_index_1.3_to_1.6x": {"min_step_ratio": round(v7_vs_bigint_min, 3),
                                                                             "idx_ratio": round(idx_ratio_7_big, 3)},
            "H6_v4_s2a_at_least_v7": {"ratio_v4_v7": round(r("uuidv4", "uuidv7", "s2a_fresh_inserts_per_s"), 3)},
            "H7_snowflake_within_15pct_of_bigint_s1": {"ratio": round(V["snowflake"]["rows_per_s_overall"] / V["bigint"]["rows_per_s_overall"], 3)},
        }
        h["H1_v4_within_20pct_of_v7_while_cached"]["held"] = h["H1_v4_within_20pct_of_v7_while_cached"]["ratio_v4_v7"] >= 0.8
        h["H2_v4_at_most_half_of_v7_past_4x_buffers"]["held"] = h["H2_v4_at_most_half_of_v7_past_4x_buffers"]["ratio_v4_v7"] <= 0.5
        h["H3_v4_wal_3x_v7_mostly_fpi"]["held"] = h["H3_v4_wal_3x_v7_mostly_fpi"]["ratio"] >= 3 and (V["uuidv4"]["s4_fpi_share"]["median"] or 0) > 0.5
        h["H4_v4_index_30pct_larger"]["held"] = h["H4_v4_index_30pct_larger"]["ratio"] >= 1.3
        h5 = h["H5_v7_within_25pct_of_bigint_every_step_and_index_1.3_to_1.6x"]
        h5["held"] = h5["min_step_ratio"] >= 0.75 and 1.3 <= h5["idx_ratio"] <= 1.6
        h["H6_v4_s2a_at_least_v7"]["held"] = h["H6_v4_s2a_at_least_v7"]["ratio_v4_v7"] >= 1.0
        h["H7_snowflake_within_15pct_of_bigint_s1"]["held"] = abs(1 - h["H7_snowflake_within_15pct_of_bigint_s1"]["ratio"]) <= 0.15
        h["headline_falsified"] = not (h["H1_v4_within_20pct_of_v7_while_cached"]["held"] and h["H2_v4_at_most_half_of_v7_past_4x_buffers"]["held"])
        out["hypotheses"] = h
    return out


def main():
    runs = load()
    out = analyse(runs)
    clean = {v: [r for r in rs if r.get("host_swapouts_delta", 0) <= SWAP_LIMIT] for v, rs in runs.items()}
    out["per_run"] = [{"variant": r["variant"], "rep": r["rep"], "s1_total_seconds": r["s1_total_seconds"],
                       "host_swapouts_delta": r.get("host_swapouts_delta"), "docker_vm_mem_bytes": r["versions"].get("docker_vm_mem_bytes")}
                      for rs in runs.values() for r in rs]
    sub = analyse(clean) if all(clean.values()) else {"repeats": {v: len(r) for v, r in clean.items()}}
    out["sensitivity_without_swapped_runs"] = {"repeats": sub["repeats"], "hypotheses": sub.get("hypotheses")}
    if out.get("hypotheses") and sub.get("hypotheses"):
        out["sensitivity_flips"] = [k for k, x in out["hypotheses"].items() if isinstance(x, dict)
                                    and x.get("held") != sub["hypotheses"][k].get("held")]
    (HERE / "analysis.json").write_text(json.dumps(out, indent=1))
    V, n = out["variants"], out["repeats"]

    fmt = lambda d: f"{d['median']:,.0f} ({d['range'][0]:,}-{d['range'][1]:,})" if d and d["median"] is not None else "-"
    lines = [f"Repeats: {n}. Medians, (min-max) across repeats.", "",
             "| Key | S1 total s | rows/s, index < buffers | rows/s, index >= 4x buffers | final PK index MB | WAL B/row 16-20M | S2 fresh inserts/s | S2 big inserts/s | S3 lookups/s |",
             "|---|---|---|---|---|---|---|---|---|"]
    for v in VARIANTS:
        x = V[v]
        if not n[v]:
            continue
        lines.append(f"| {v} | {fmt(x['s1_total_seconds'])} | {fmt(x['rows_per_s_cached'])} | {fmt(x['rows_per_s_big'])} | {x['final_idx_mb']} | "
                     f"{fmt(x['wal_bytes_per_row_16_20M'])} | {fmt(x['s2a_fresh_inserts_per_s'])} | {fmt(x['s2b_big_inserts_per_s'])} | {fmt(x['s3_lookups_per_s'])} |")
    lines += ["", "Rows/s per 1M-row step (median):", "", "| M rows | " + " | ".join(v for v in VARIANTS if n[v]) + " |",
              "|---|" + "---|" * sum(1 for v in VARIANTS if n[v])]
    for k in V["uuidv4"]["rows_per_s_by_step_median"] if n["uuidv4"] else []:
        lines.append(f"| {k} | " + " | ".join(f"{V[v]['rows_per_s_by_step_median'].get(k, 0):,}" for v in VARIANTS if n[v]) + " |")
    (HERE / "tables.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(json.dumps(out.get("hypotheses"), indent=1))
    print("sensitivity (no swapped runs):", out["sensitivity_without_swapped_runs"]["repeats"], "flips:", out.get("sensitivity_flips"))


if __name__ == "__main__":
    main()
