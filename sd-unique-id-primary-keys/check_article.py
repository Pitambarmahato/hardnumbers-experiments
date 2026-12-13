#!/usr/bin/env python3
"""Check the article draft against analysis.json: every expected figure must appear, and every number in the draft
that is not derived from the data is listed for a manual look. Usage: .venv/bin/python3 check_article.py <draft.md>"""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
d = json.loads((HERE / "analysis.json").read_text())
V, H = d["variants"], d["hypotheses"]
md = Path(sys.argv[1]).read_text()
r = lambda x: int(x + 0.5)  # round half up, as the article does
c = lambda x: f"{r(x):,}"
expected = {}
for v, x in V.items():
    expected[f"{v} cached"] = c(x["rows_per_s_cached"]["median"])
    expected[f"{v} big"] = c(x["rows_per_s_big"]["median"])
    expected[f"{v} cached range"] = f"{x['rows_per_s_cached']['range'][0]:,}-{x['rows_per_s_cached']['range'][1]:,}"
    expected[f"{v} big range"] = f"{x['rows_per_s_big']['range'][0]:,}-{x['rows_per_s_big']['range'][1]:,}"
    expected[f"{v} s1 total"] = f"{r(x['s1_total_seconds']['median'])} s"
    expected[f"{v} s1 range"] = f"({x['s1_total_seconds']['range'][0]}-{x['s1_total_seconds']['range'][1]})"
    expected[f"{v} idx"] = f"{r(x['final_idx_mb'])} MB"
    expected[f"{v} heap"] = f"{c(x['final_heap_mb'])} MB"
    expected[f"{v} s4 wal"] = f"{c(x['s4_wal_bytes_per_row'])} B"
    expected[f"{v} s2a"] = c(x["s2a_fresh_inserts_per_s"]["median"])
    expected[f"{v} s2a p99"] = f"{x['s2a_p99_ms']:.1f} ms"
    expected[f"{v} s2b"] = c(x["s2b_big_inserts_per_s"]["median"])
    expected[f"{v} s2b p99"] = f"{x['s2b_p99_ms']:.1f} ms"
    expected[f"{v} s3"] = c(x["s3_lookups_per_s"]["median"])
    expected[f"{v} s3 blocks"] = c(x["s3_idx_blks_read"])
    for k in (1, 4, 8, 12, 16, 20):
        expected[f"{v} step {k}"] = c(x["rows_per_s_by_step_median"][str(k)] if str(k) in x["rows_per_s_by_step_median"] else x["rows_per_s_by_step_median"][k])
expected["v4 fpi share"] = f"{round(100 * V['uuidv4']['s4_fpi_share']['median'])}%"
expected["H1 ratio"] = f"{H['H1_v4_within_20pct_of_v7_while_cached']['ratio_v4_v7']:.2f}x"
expected["H2 ratio"] = f"{H['H2_v4_at_most_half_of_v7_past_4x_buffers']['ratio_v4_v7']:.2f}x"
expected["H3 ratio"] = f"{H['H3_v4_wal_3x_v7_mostly_fpi']['ratio']:.1f}x"
expected["H4 pct"] = f"{100 * (H['H4_v4_index_30pct_larger']['ratio'] - 1):.1f}%"
expected["H5 min"] = f"{H['H5_v7_within_25pct_of_bigint_every_step_and_index_1.3_to_1.6x']['min_step_ratio']:.2f}x"
expected["H5 idx"] = f"{H['H5_v7_within_25pct_of_bigint_every_step_and_index_1.3_to_1.6x']['idx_ratio']:.2f}x"
expected["H6 ratio"] = f"{H['H6_v4_s2a_at_least_v7']['ratio_v4_v7']:.2f}x"
expected["H7 all"] = f"{H['H7_snowflake_within_15pct_of_bigint_s1']['ratio']:.3f}"
expected["H7 clean"] = f"{d['sensitivity_without_swapped_runs']['hypotheses']['H7_snowflake_within_15pct_of_bigint_s1']['ratio']:.3f}"
expected["4.8x"] = f"{V['uuidv7']['rows_per_s_big']['median'] / V['uuidv4']['rows_per_s_big']['median']:.1f} times"
expected["13x wal"] = f"{V['uuidv4']['s4_wal_bytes_per_row'] / V['uuidv7']['s4_wal_bytes_per_row']:.0f} times the WAL"

missing = {k: s for k, s in expected.items() if s not in md}
for k, s in missing.items():
    print(f"MISSING {k}: {s!r}")
print(f"{len(expected) - len(missing)}/{len(expected)} expected figures found")
body = md.split("\n---\n", 1)[1]
known = set(re.findall(r"\d[\d,.]*", " ".join(expected.values())))
other = sorted({n for n in re.findall(r"(?<![\w/.-])\d[\d,.]*\d|(?<![\w/.-])\d(?![\w])", body) if n not in known}, key=lambda n: (len(n), n))
print("numbers not derived above (check by hand):", ", ".join(other))
sys.exit(1 if missing else 0)
