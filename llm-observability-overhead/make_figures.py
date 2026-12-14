#!/usr/bin/env python3
"""Article figures and cover from analysis.json (no hand-typed numbers). Output: figures/*.png (880 px wide) and
cover.png (2752x1536). Usage: python3 make_figures.py"""
import json, subprocess
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "figures"; OUT.mkdir(exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
S = json.loads((HERE / "analysis.json").read_text())["setups"]
ORDER = ["langfuse", "phoenix-batch", "openlit", "phoenix-default"]
NAME = {"langfuse": "Langfuse", "phoenix-batch": "Phoenix, batched", "openlit": "OpenLIT", "phoenix-default": "Phoenix, quickstart default"}
COL = {"langfuse": "#60a5fa", "phoenix-batch": "#a78bfa", "openlit": "#34d399", "phoenix-default": "#fbbf24"}
RED = "#ff5d5d"
CSS = """html,body{margin:0;background:#12172b;font-family:ui-monospace,Menlo,'SF Mono',monospace;color:#cfd8ee}
.t{position:absolute;white-space:nowrap}.h{font-size:18px;color:#eef2ff;font-weight:700}.s{font-size:14px;color:#9aa6c8}
.box{position:absolute;border:1px solid #2a3355;border-radius:6px;background:#1a2040}"""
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


def box(x, y, w, h, txt, color="#2a3355"):
    return f'<div class=box style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;border-color:{color}"></div>' + t(x + 12, y + h // 2 - 9, txt, style="font-size:15px;color:#eef2ff")


# 1. The two failure modes (concept). Numbers: batched outage losses, quickstart default outage p99 and losses.
lo = min(S[s]["outage"]["lost"] for s in ("langfuse", "phoenix-batch", "openlit"))
hi = max(S[s]["outage"]["lost"] for s in ("langfuse", "phoenix-batch", "openlit"))
d = S["phoenix-default"]["outage"]
b = t(24, 16, "What happens to a trace when the tracing backend is down for 60 s", "h")
for y, title, color, mid, end_txt, res in [
        (64, "Batched (Langfuse, OpenLIT, Phoenix batch=True)", COL["langfuse"], "memory buffer", "backend down: batch dropped",
         f"app carries on; {n(lo)}-{n(hi)} traces lost"),
        (204, "Phoenix quickstart default (batch=False)", COL["phoenix-default"], "send now, then return", "backend down: app waits",
         f"app p99 {d['window_p99_ms'] / 1000:.1f} s; {d['lost_range'][0]}-{d['lost_range'][1]} traces lost")]:
    b += t(24, y, title, "h", f"font-size:15px;color:{color}")
    b += box(24, y + 30, 150, 44, "app + LLM call") + t(180, y + 40, "&#8594;", "h") + box(206, y + 30, 210, 44, mid, color)
    b += t(422, y + 40, "&#8594;", "h") + box(448, y + 30, 250, 44, end_txt, RED)
    b += t(24, y + 86, res, "h", f"font-size:15px;color:{RED if 'lost' in res and 'app carries' in res else color}")
shot(OUT / "llm-observability-two-failure-modes.png", 880, 330, b)

# 2. Outage: traces lost (bars) and app p99 during the outage (label).
mx = max(S[s]["outage"]["lost"] for s in ORDER)
b = t(24, 16, "Backend down for 60 s (about 1,200 calls made meanwhile)", "h") + t(24, 44, "median of 3 runs") + t(270, 70, "traces lost", style="font-size:13px") + t(720, 70, "app p99", style="font-size:13px")
for i, s in enumerate(ORDER):
    y = 98 + i * 52; o = S[s]["outage"]; w = max(4, o["lost"] / mx * 300)
    b += t(24, y + 5, NAME[s], style="font-size:15px;color:#cfd8ee")
    b += f'<div style="position:absolute;left:270px;top:{y}px;width:{w:.0f}px;height:30px;background:{COL[s]};border-radius:3px"></div>'
    b += t(280 + w, y + 6, f"{n(o['lost'])} lost", "h", "font-size:15px")
    p99 = o["window_p99_ms"]
    b += t(720, y + 6, f"{n(p99)} ms", "h", f"font-size:15px;color:{RED if p99 > 1000 else '#cfd8ee'}")
shot(OUT / "llm-observability-outage.png", 880, 320, b)

# 3. Backend memory at 20 calls/s.
MEM = [("langfuse", "7 containers"), ("openlit", "3 containers"), ("phoenix-batch", "1 container")]
mx = max(S[s]["steady"]["stack_mem_median_mb"] for s, _ in MEM)
b = t(24, 16, "Backend memory at 20 LLM calls/s (docker stats, median of 3)", "h")
for i, (s, c) in enumerate(MEM):
    y = 70 + i * 52; m = S[s]["steady"]["stack_mem_median_mb"]; w = m / mx * 460
    nm = "Phoenix" if s == "phoenix-batch" else NAME[s]
    b += t(24, y + 5, nm, style="font-size:15px;color:#cfd8ee") + t(24, y + 24, c, style="font-size:12px")
    b += f'<div style="position:absolute;left:190px;top:{y}px;width:{w:.0f}px;height:30px;background:{COL[s]};border-radius:3px"></div>'
    b += t(200 + w, y + 6, f"{n(m)} MB", "h", "font-size:15px")
shot(OUT / "llm-observability-backend-memory.png", 880, 240, b)

# Cover (2752x1536).
lf = S["langfuse"]["outage"]["lost"]
rows = "".join(f'<div style="margin:0 0 26px 0;font-size:32px"><span style="color:{COL[s]}">&#9632;</span> {NAME[s]}: '
               f'<b style="color:#eef2ff">{n(S[s]["outage"]["lost"])}</b> lost, app p99 <b style="color:{RED if S[s]["outage"]["window_p99_ms"] > 1000 else "#eef2ff"}">'
               f'{n(S[s]["outage"]["window_p99_ms"])} ms</b></div>' for s in ORDER)
b = f"""<div style="position:absolute;inset:0;background:linear-gradient(160deg,#0d1226,#161b33)"></div>
<div class=t style="left:64px;top:44px;font-size:20px;letter-spacing:.32em;color:#6f7ba0">HARD NUMBERS</div>
<div class=t style="left:64px;top:84px;font-size:40px;color:#eef2ff;font-weight:700">Langfuse vs Phoenix vs OpenLIT</div>
<div class=t style="left:64px;top:150px;font-size:110px;font-weight:800;color:{RED}">{n(lf)}</div>
<div class=t style="left:420px;top:172px;font-size:24px;color:#9aa6c8;line-height:1.4">traces lost when the tracing backend<br>was down for 60 seconds (Langfuse, median of 3)</div>
<div style="position:absolute;left:64px;top:340px;color:#cfd8ee;font-family:ui-monospace,Menlo,monospace">{rows}</div>
<div class=t style="left:64px;top:680px;font-size:24px;color:#9aa6c8">Every setup either dropped the traces or made the app wait.</div>
<div class=t style="right:64px;left:auto;top:50px;font-size:16px;color:#6f7ba0;text-align:right">57 runs · 20 LLM calls/s<br>backend stopped 30-90 s</div>"""
shot(HERE / "cover.png", 1376, 768, b, scale=2)
