#!/usr/bin/env python3
"""Check the article draft against results/analysis.json: every expected figure must appear in the draft.
Usage: python3 check_article.py <draft.md>"""
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

A = json.loads((Path(__file__).parent / "results" / "analysis.json").read_text())
md = Path(sys.argv[1]).read_text()
CAP, ST, H, AD, FU = A["capacity"], A["steps"], A["hypotheses"], A["added_ttft_p50_ms_vs_direct"], A["followup_fastify_ws_abort"]
D = H["H3"]["by_setup"]
n = lambda x: f"{int(Decimal(str(x)).quantize(Decimal('1'), ROUND_HALF_UP)):,}"
f1 = lambda x: str(Decimal(str(x)).quantize(Decimal("0.1"), ROUND_HALF_UP))
f2 = lambda x: str(Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP))
exp = {}

# capacity table rows and medians
NAME = {"fastapi|sse": "FastAPI, SSE", "fastapi|ws": "FastAPI, WebSocket", "fastify|sse": "Fastify, SSE", "fastify|ws": "Fastify, WebSocket"}
for k, c in CAP.items():
    r = c["rounds"]
    exp[f"cap row {k}"] = f"| {NAME[k]} | {n(r['1']['highest_pass'])} | {n(r['2']['highest_pass'])} | {n(r['3']['highest_pass'])} | {n(c['median_highest_pass'])} |"
exp["H1 ratio"] = f"{f1(H['H1']['ratio'])}x"
per = [CAP["fastify|sse"]["rounds"][x]["highest_pass"] / CAP["fastapi|sse"]["rounds"][x]["highest_pass"] for x in ("1", "2", "3")]
exp["H1 per round"] = f"{f2(per[0])}x, {f1(per[1])}x and {f2(per[2])}x"
for nn in (200, 400):
    s = ST[f"fastapi|sse|{nn}"]
    exp[f"fastapi sse p99 range {nn}"] = f"{n(s['ttft_p99_range'][0])} to {n(s['ttft_p99_range'][1])} ms at {nn}"

# first-token table
for nn in (100, 200, 300, 600, 1000):
    d, fy = ST[f"direct|upstream|{nn}"], ST[f"fastify|sse|{nn}"]
    fa = ST.get(f"fastapi|sse|{nn}")
    row = f"| {n(nn)} | {f1(d['ttft_p50_ms'])} ms | " + (f"{f1(fa['ttft_p50_ms'])} ms" if fa else "not run") + f" | {f1(fy['ttft_p50_ms'])} ms | "
    row += (f"{n(fa['cpu_med'])}% | " if fa else "| ") + f"{n(fy['cpu_med'])}% |"
    exp[f"ttft row {nn}"] = row
exp["added fastapi 100"] = f"FastAPI added {f1(AD['fastapi|sse|100'])} ms"
exp["added fastify 100"] = f"Fastify {f1(AD['fastify|sse|100'])} ms"
small = [v for k, v in AD.items() if int(k.split("|")[2]) <= 150]
exp["added range <=150"] = f"{f1(min(small))} to {f1(max(small))} ms"
g = {s["n"]: s["fastapi_minus_fastify_ms"] for s in H["H2"]["steps"]}
exp["H2 low gaps"] = f"{f1(min(abs(g[x]) for x in (50, 100, 150)))} to {f1(max(abs(g[x]) for x in (50, 100, 150)))} ms"
exp["H2 200"] = f"{f1(g[200])} ms at 200"
exp["H2 300"] = f"{f1(g[300])} ms at 300"
exp["cpu 300"] = f"{n(ST['fastapi|sse|300']['cpu_med'])}% CPU at 300 streams vs {n(ST['fastify|sse|300']['cpu_med'])}%"
exp["fastapi 800"] = f"{n(ST['fastapi|sse|800']['ttft_p50_ms'])} ms at 800"
exp["fastapi 300 p50 alt"] = f"{n(ST['fastapi|sse|300']['ttft_p50_ms'])} ms at 300"
exp["fastify 1000 alt"] = f"{n(ST['fastify|sse|1000']['ttft_p50_ms'])} ms at 1,000"

# disconnect table
def ms(s):
    v = s * 1000
    return f"{f1(v)} ms" if v < 10 else f"{n(v)} ms"
for k, v in D.items():
    exp[f"disc row {k}"] = (f"| {NAME[k]} | {ms(v['upstream_stop_after_close_median_s'])} | {v['streams_completed_anyway']} of {v['streams']} | "
                            f"{n(v['extra_chunks_total'])} |")
exp["fastify ws median chunks"] = f"median of {n(D['fastify|ws']['extra_chunks_median'])} chunks"
r = D["fastapi|sse"]["per_round_completed_anyway"]
exp["fastapi strays per round"] = f"({r[0]}, {r[1]} and {r[2]} per round)"
exp["followup median"] = f"{ms(FU['upstream_stop_after_close_median_s'])} after the hang-up (median, {ms(FU['upstream_stop_after_close_max_s'])} at most)"
exp["followup extra"] = f"more than {FU['extra_chunks_max']} extra chunk"
exp["followup streams"] = f"[Observed, {FU['streams']} streams]"

# memory and H5
exp["H4"] = f"{n(H['H4']['fastapi_mb_per_1000_streams'])} MB per 1,000 streams for FastAPI and {n(H['H4']['fastify_mb_per_1000_streams'])} MB for Fastify, a ratio of {f2(H['H4']['ratio'])}x"
exp["H5"] = f"{f2(H['H5']['fastapi']['ws_over_sse'])}x for FastAPI and {f2(H['H5']['fastify']['ws_over_sse'])}x for Fastify"

# failure cases
s = ST["fastify|sse|1500"]
exp["fastify 1500"] = f"median first token was {f1(s['ttft_p50_ms'])} ms but the p99 was {n(s['ttft_p99_ms'])} ms"
exp["run counts"] = f"{A['n_load_cells']} load steps and {A['n_disconnect_cells']} disconnect tests"

missing = {k: v for k, v in exp.items() if v not in md}
for k, v in missing.items():
    print(f"MISSING {k}: {v!r}")
print(f"{len(exp) - len(missing)}/{len(exp)} expected figures found")
sys.exit(1 if missing else 0)
