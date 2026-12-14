#!/usr/bin/env python3
"""Check the article draft against analysis.json: every expected figure must appear in the draft.
Usage: python3 check_article.py <draft.md>"""
import json, sys
from pathlib import Path

d = json.loads((Path(__file__).parent / "analysis.json").read_text())
S, B, H = d["setups"], d["baselines"], d["hypotheses"]
md = Path(sys.argv[1]).read_text()
n = lambda x: f"{int(x + 0.5):,}"
from decimal import Decimal, ROUND_HALF_UP
f1 = lambda x: str(Decimal(str(x)).quantize(Decimal("0.1"), ROUND_HALF_UP))  # half up, as the article rounds
exp = {}
for s, x in S.items():
    st = x["steady"]
    exp[f"{s} added p50"] = f"+{f1(st['added_p50_ms'])}"
    exp[f"{s} added p99"] = f"+{f1(st['added_p99_ms'])}"
    exp[f"{s} cpu"] = f"{st['added_cpu_ms_per_call']:.2f} ms"
    exp[f"{s} mem"] = f"{n(st['stack_mem_median_mb'])} MB"
    exp[f"{s} stack cpu"] = f"{st['stack_cpu_pct_median']}%"
    o = x["outage"]
    exp[f"{s} outage lost"] = n(o["lost"]) if o["lost"] > 10 else f"{o['lost']} ({o['lost_range'][0]}-{o['lost_range'][1]})"
    exp[f"{s} outage range"] = f"({n(o['lost_range'][0])}-{n(o['lost_range'][1])})"
    exp[f"{s} outage p99"] = f"{n(o['window_p99_ms'])} ms"
    exp[f"{s} outage p99 range"] = f"({n(o['window_p99_range'][0])}-{n(o['window_p99_range'][1])})"
    exp[f"{s} outage errors"] = f"| {o['errors']} |"
    p = x["pause"]
    if p["lost"] >= 0:
        exp[f"{s} pause lost"] = f"{n(p['lost'])} ({n(p['lost_range'][0])}-{n(p['lost_range'][1])})"
    exp[f"{s} pause p99"] = f"{n(p['window_p99_ms'])} ms"
    k = x["kill"]
    exp[f"{s} kill"] = f"{k['lost']} ({k['lost_range'][0]}-{k['lost_range'][1]})"
exp["phoenix-default outage p99 s"] = f"{S['phoenix-default']['outage']['window_p99_ms'] / 1000:.1f} seconds"
exp["phoenix-default pause max"] = f"{S['phoenix-default']['pause']['max_ms'] / 1000:.1f} s"
exp["openlit outage p99 rise"] = f"{n(S['openlit']['outage']['window_p99_ms'] - B['baseline@openlit']['p99_ms'])} ms"
exp["H6 ratio"] = f"{H['H6_langfuse_mem_3x_phoenix']['ratio']:.1f}x"
exp["pause rise phoenix-default"] = f"{(S['phoenix-default']['pause']['window_p99_ms'] - B['baseline@phoenix']['p99_ms']) / 1000:.1f} s"
missing = {k: v for k, v in exp.items() if v not in md}
for k, v in missing.items():
    print(f"MISSING {k}: {v!r}")
print(f"{len(exp) - len(missing)}/{len(exp)} expected figures found")
sys.exit(1 if missing else 0)
