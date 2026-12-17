#!/usr/bin/env python3
"""Article figures and cover from results/analysis.json (no hand-typed numbers).
Output: figures/*.png (880 px wide) and cover.png (2752x1536). Usage: python3 make_figures.py
Palette validated with the dataviz validator (dark, surface #12172b): FastAPI #10b981, Fastify #3b82f6."""
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "figures"
OUT.mkdir(exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
A = json.loads((HERE / "results" / "analysis.json").read_text())
CAP, H3, ST = A["capacity"], A["hypotheses"]["H3"]["by_setup"], A["steps"]
FU = A["followup_fastify_ws_abort"]
COL = {"fastapi": "#10b981", "fastify": "#3b82f6", "direct": "#8a94b3"}
RED = "#ff5d5d"
NAME = {"fastapi|sse": "FastAPI, SSE", "fastapi|ws": "FastAPI, WebSocket",
        "fastify|sse": "Fastify, SSE", "fastify|ws": "Fastify, WebSocket"}
CSS = """html,body{margin:0;background:#12172b;font-family:ui-monospace,Menlo,'SF Mono',monospace;color:#cfd8ee}
.t{position:absolute;white-space:nowrap}.h{font-size:18px;color:#eef2ff;font-weight:700}.s{font-size:14px;color:#9aa6c8}"""
n = lambda x: f"{int(x + 0.5):,}"


def shot(path, w, h, body, scale=1):
    html = path.with_suffix(".html")
    html.write_text(f"<!doctype html><meta charset=utf-8><style>{CSS}html,body{{width:{w}px;height:{h}px;overflow:hidden;position:relative}}</style>{body}")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={scale}",
                    f"--window-size={w},{h}", f"--screenshot={path}", "file://" + str(html)], capture_output=True, timeout=90)
    html.unlink()
    print("wrote", path, path.stat().st_size // 1024, "KB")


def t(x, y, txt, cls="s", style=""):
    return f'<div class=t style="left:{x}px;top:{y}px;{style}"><span class={cls}>{txt}</span></div>'


def bar(x, y, w, h, color):
    return f'<div style="position:absolute;left:{x}px;top:{y}px;width:{max(4, w):.0f}px;height:{h}px;background:{color};border-radius:0 4px 4px 0"></div>'


def dur(s):
    if s < 0.01:
        return f"{s * 1000:.1f} ms"
    return f"{s * 1000:.0f} ms" if s < 1 else f"{s:.1f} s"


# 1. Disconnect: how long the upstream LLM stream ran after the user hung up.
rows = [(k, H3[k]) for k in ("fastapi|sse", "fastapi|ws", "fastify|sse", "fastify|ws")]
mx = max(v["upstream_stop_after_close_median_s"] for _, v in rows)
b = t(24, 16, "Tab closed 2 s into a 6 s answer: how long the LLM call kept running", "h", "font-size:16px")
b += t(24, 44, f"median of {rows[0][1]['streams']} streams per setup (3 rounds x 200), docs-style default code")
b += t(640, 74, "ran to the end", style="font-size:12px")
for i, (k, v) in enumerate(rows):
    y = 98 + i * 46
    s = v["upstream_stop_after_close_median_s"]
    leak = s > 1
    b += t(24, y + 5, NAME[k], style="font-size:15px;color:#cfd8ee")
    b += bar(230, y, s / mx * 300, 28, COL[k.split("|")[0]])
    b += t(240 + max(4, s / mx * 300), y + 5, dur(s), "h", f"font-size:15px;color:{RED if leak else '#eef2ff'}")
    b += t(640, y + 5, f"{v['streams_completed_anyway']} / {v['streams']}", "h", f"font-size:15px;color:{RED if leak else '#eef2ff'}")
y = 98 + 4 * 46 + 6
b += t(24, y + 5, "Fastify, WS + abort", style="font-size:15px;color:#cfd8ee")
b += bar(230, y, FU["upstream_stop_after_close_median_s"] / mx * 300, 28, COL["fastify"])
b += t(240 + 4, y + 5, dur(FU["upstream_stop_after_close_median_s"]), "h", "font-size:15px")
b += t(24, y + 40, "WS + abort: same route, plus an AbortController that cancels the fetch on close (follow-up)", style="font-size:12px")
b += t(640, y + 5, f"{FU['streams_completed_anyway']} / {FU['streams']}", "h", "font-size:15px")
shot(OUT / "llm-streaming-disconnect.png", 880, 360, b)

# 2. Capacity: highest passing step, median of 3 rounds, with the round range.
order = sorted(CAP, key=lambda k: CAP[k]["median_highest_pass"], reverse=True)
mx = max(CAP[k]["median_highest_pass"] for k in order)
b = t(24, 16, "Concurrent LLM streams one process holds (1 CPU core)", "h")
b += t(24, 44, "highest passing step (first token p99 <= 500 ms, >= 99% tokens, 0 errors), median of 3")
for i, k in enumerate(order):
    y = 84 + i * 50
    c = CAP[k]
    rs = [v["highest_pass"] for v in c["rounds"].values()]
    w = c["median_highest_pass"] / mx * 430
    b += t(24, y + 5, NAME[k], style="font-size:15px;color:#cfd8ee")
    b += bar(230, y, w, 30, COL[k.split("|")[0]])
    b += t(240 + w, y + 6, f"{n(c['median_highest_pass'])}", "h", "font-size:15px")
    b += t(300 + w, y + 8, f"rounds {n(min(rs))}-{n(max(rs))}" if min(rs) != max(rs) else "all rounds", style="font-size:12px")
shot(OUT / "llm-streaming-capacity.png", 880, 300, b)

# 3. Median time to first token vs open streams (SSE), with the no-framework baseline.
W, H, X0, Y0, PW, PH = 880, 340, 70, 70, 560, 220
xmax, ymax = 1000, 600
xs = lambda v: X0 + v / xmax * PW
ys = lambda v: Y0 + PH - min(v, ymax) / ymax * PH
svg = [f'<svg width="{W}" height="{H}" style="position:absolute;left:0;top:0">']
for gy in (0, 200, 400, 600):
    svg.append(f'<line x1="{X0}" x2="{X0 + PW}" y1="{ys(gy)}" y2="{ys(gy)}" stroke="#2a3355" stroke-width="1"/>')
    svg.append(f'<text x="{X0 - 10}" y="{ys(gy) + 4}" fill="#9aa6c8" font-size="12" text-anchor="end" font-family="ui-monospace,Menlo">{gy}</text>')
for gx in (0, 200, 400, 600, 800, 1000):
    svg.append(f'<text x="{xs(gx)}" y="{Y0 + PH + 20}" fill="#9aa6c8" font-size="12" text-anchor="middle" font-family="ui-monospace,Menlo">{gx:,}</text>')
svg.append(f'<line x1="{X0}" x2="{X0 + PW}" y1="{ys(500)}" y2="{ys(500)}" stroke="{RED}" stroke-width="1" stroke-dasharray="4 4"/>')
ends = []
for key, col, label in (("direct|upstream", COL["direct"], "no framework"), ("fastapi|sse", COL["fastapi"], "FastAPI"),
                        ("fastify|sse", COL["fastify"], "Fastify")):
    pts = sorted((int(k.split("|")[2]), v["ttft_p50_ms"]) for k, v in ST.items()
                 if k.startswith(key + "|") and int(k.split("|")[2]) <= xmax)
    d = " ".join(f"{'M' if i == 0 else 'L'}{xs(x):.1f},{ys(y):.1f}" for i, (x, y) in enumerate(pts))
    svg.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
    for x, y in pts:
        svg.append(f'<circle cx="{xs(x):.1f}" cy="{ys(y):.1f}" r="4" fill="{col}" stroke="#12172b" stroke-width="2"/>')
    ends.append((pts[-1], label, col))
svg.append("</svg>")
b = "".join(svg)
b += t(24, 16, "Median time to first token vs open SSE streams (ms)", "h")
b += t(24, 42, "median of 3 rounds; first LLM token at 20 ms; dashed: 500 ms p99 pass limit")
for (x, y), label, col in ends:
    b += t(xs(x) + 10, ys(y) - 9, f"{label} {y:.0f} ms", "h", f"font-size:13px")
b += t(X0 + PW // 2 - 60, Y0 + PH + 32, "open streams", style="font-size:12px")
shot(OUT / "llm-streaming-first-token.png", W, H, b)

# Cover (2752x1536 at scale 2).
fw = H3["fastify|ws"]
rows = "".join(
    f'<div style="margin:0 0 22px 0;font-size:30px"><span style="color:{COL[k.split("|")[0]]}">&#9632;</span> {NAME[k]}: '
    f'<b style="color:#eef2ff">{n(CAP[k]["median_highest_pass"])}</b> streams per core</div>' for k in order)
b = f"""<div style="position:absolute;inset:0;background:linear-gradient(160deg,#0d1226,#161b33)"></div>
<div class=t style="left:64px;top:44px;font-size:20px;letter-spacing:.32em;color:#6f7ba0">HARD NUMBERS</div>
<div class=t style="left:64px;top:84px;font-size:40px;color:#eef2ff;font-weight:700">FastAPI vs Fastify: streaming LLM tokens</div>
<div class=t style="left:64px;top:150px;font-size:110px;font-weight:800;color:{RED}">{fw['streams_completed_anyway']}/{fw['streams']}</div>
<div class=t style="left:610px;top:172px;font-size:24px;color:#9aa6c8;line-height:1.4">abandoned answers the Fastify WebSocket example<br>kept pulling from the LLM to the end</div>
<div style="position:absolute;left:64px;top:340px;color:#cfd8ee;font-family:ui-monospace,Menlo,monospace">{rows}</div>
<div class=t style="left:64px;top:640px;font-size:24px;color:#9aa6c8">The other three setups stopped the LLM call within {dur(max(H3[k]['upstream_stop_after_close_median_s'] for k in ('fastapi|sse','fastapi|ws','fastify|sse')))} (median).</div>
<div class=t style="right:64px;left:auto;top:50px;font-size:16px;color:#6f7ba0;text-align:right">{A['n_load_cells'] + A['n_disconnect_cells']} test runs · 3 rounds<br>1 process, 1 CPU core each</div>"""
shot(HERE / "cover.png", 1376, 768, b, scale=2)
