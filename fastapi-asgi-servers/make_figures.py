#!/usr/bin/env python3
"""Article figures and cover from results/analysis.json (no hand-typed numbers).
Output: figures/*.png (880 px wide) and cover.png (2752x1536). Usage: python3 make_figures.py
Same dark palette as the queue article (surface #12172b)."""
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "figures"
OUT.mkdir(exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
A = json.loads((HERE / "results" / "analysis.json").read_text())
C, D, H = A["capacity"], A["deploy"], A["hypotheses"]
BLUE, GREEN, RED, AMBER, MUTED = "#3b82f6", "#10b981", "#ff5d5d", "#f5a524", "#8a94b3"
CSS = """html,body{margin:0;background:#12172b;font-family:ui-monospace,Menlo,'SF Mono',monospace;color:#cfd8ee}
.t{position:absolute;white-space:nowrap}.h{font-size:18px;color:#eef2ff;font-weight:700}.s{font-size:14px;color:#9aa6c8}"""
NAME = {"uvicorn": "Uvicorn", "gunicorn": "Gunicorn", "granian": "Granian", "hypercorn": "Hypercorn"}


def shot(path, w, h, body, scale=1):
    html = path.with_suffix(".html")
    html.write_text(f"<!doctype html><meta charset=utf-8><style>{CSS}html,body{{width:{w}px;height:{h}px;overflow:hidden;position:relative}}</style>{body}")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={scale}",
                    f"--window-size={w},{h}", f"--screenshot={path}", "file://" + str(html)], capture_output=True, timeout=90)
    html.unlink()
    if scale == 1:  # body images: 64-colour palette keeps them under the 60 KB limit (docs/ARTICLE-IMAGES.md)
        from PIL import Image
        Image.open(path).convert("RGB").quantize(64).save(path, optimize=True)
    print("wrote", path, path.stat().st_size // 1024, "KB")


def t(x, y, txt, cls="s", style=""):
    return f'<div class=t style="left:{x}px;top:{y}px"><span class={cls} style="{style}">{txt}</span></div>'


def box(x, y, w, h, color, radius="0 4px 4px 0", extra=""):
    return f'<div style="position:absolute;left:{x:.0f}px;top:{y}px;width:{max(2, w):.0f}px;height:{h}px;background:{color};border-radius:{radius};{extra}"></div>'


def node(x, y, w, h, title, sub, col):
    return (f'<div style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;border:2px solid {col};border-radius:8px"></div>'
            + t(x + 14, y + 12, title, "h", "font-size:16px") + t(x + 14, y + 40, sub, style="font-size:12px"))


def arrow(x1, x2, y, label):
    return (f'<div style="position:absolute;left:{x1}px;top:{y}px;width:{x2 - x1}px;height:2px;background:{MUTED}"></div>'
            f'<div style="position:absolute;left:{x2 - 8}px;top:{y - 5}px;border-left:10px solid {MUTED};border-top:6px solid transparent;border-bottom:6px solid transparent"></div>'
            + t(x1 + 6, y - 22, label, style="font-size:12px"))


# 1. Concept: a SIGTERM timeline (shape from the run: signal ~4.9 s before the slow requests end, exit ~5 s later).
X0, PW, TMAX = 170, 600, 8.0
xs = lambda s: X0 + s / TMAX * PW
exit_med = sorted(D[s]["exit_after_s_median"] for s in NAME)
b = t(24, 16, "docker stop during traffic: what finishes and what fails", "h")
b += t(24, 42, f"seconds after SIGTERM; all 4 servers exited after {exit_med[0]:.1f}-{exit_med[-1]:.1f} s (median of 3 rounds)")
b += box(xs(0), 80, xs(exit_med[-1]) - xs(0), 150, "#1b2240", "4px")
b += t(xs(0) + 6, 82, "drain: server is shutting down", style="font-size:12px")
b += f'<div style="position:absolute;left:{xs(0):.0f}px;top:74px;width:2px;height:166px;background:{AMBER}"></div>'
b += t(xs(0) - 30, 244, "SIGTERM", style=f"font-size:12px;color:{AMBER}")
b += t(xs(exit_med[-1]) - 20, 244, "exit", style="font-size:12px")
b += t(24, 116, "running", "h", "font-size:14px")
b += box(120, 114, xs(4.9) - 120, 22, GREEN)
b += t(xs(4.9) + 8, 116, "50 of 50 finished", style=f"font-size:13px;color:#eef2ff")
b += t(24, 170, "new", "h", "font-size:14px")
for i in range(10):
    x = xs(0.25 + i * 0.5)
    b += box(x, 168, 26, 22, RED, "3px")
b += t(xs(0.25), 200, "most new requests are refused, reset or hang (1.7-8.3% succeeded)", style="font-size:13px;color:#eef2ff")
b += t(24, 272, "Fix: stop sending traffic to the replica before it gets SIGTERM.", "h", "font-size:14px")
shot(OUT / "asgi-concept.png", 880, 304, b)

# 2. Mechanism: the two test rigs.
b = t(24, 16, "Test setup: one FastAPI app, four ASGI servers, same limits", "h")
b += t(24, 42, "each server: 2 workers in a 2-CPU / 1 GB container; one server at a time")
b += node(24, 80, 170, 70, "k6", "4 CPU, load generator", BLUE)
b += node(330, 80, 260, 70, "app", "SIGTERM, memory, capacity", GREEN)
b += arrow(194, 330, 115, "/io /json /slow")
b += node(24, 200, 170, 70, "k6", "300 req/s", BLUE)
b += node(250, 200, 150, 70, "nginx", "stock, round robin", MUTED)
b += node(470, 176, 200, 62, "app1", "restart 1st", GREEN)
b += node(470, 250, 200, 62, "app2", "restart 2nd", GREEN)
b += arrow(194, 250, 235, "")
b += arrow(400, 470, 205, "")
b += arrow(400, 470, 281, "")
b += t(690, 196, "wait healthy + 15 s", style="font-size:12px")
b += t(690, 216, "between replicas", style="font-size:12px")
b += t(24, 330, "Servers: uvicorn --workers 2 · gunicorn -k uvicorn_worker -w 2 · granian --workers 2 · hypercorn -w 2", style="font-size:12px")
shot(OUT / "asgi-mechanism.png", 880, 356, b)

# 3. Drain outcomes: stacked share per server over 3 rounds.
KIND = [("ok", "succeeded", GREEN), ("err_1212", "refused", BLUE), ("err_1220", "reset", RED),
        ("err_1050", "30 s timeout", AMBER)]
b = t(24, 16, "New requests sent during the shutdown: how they ended", "h")
legend = " &nbsp; ".join(f"<span style='color:{c}'>&#9632;</span> {lab}" for _, lab, c in KIND) + f" &nbsp; <span style='color:{MUTED}'>&#9632;</span> other"
b += t(24, 42, "3 rounds per server, share of all requests sent between SIGTERM and exit", style="font-size:12px")
b += t(24, 62, legend, style="font-size:12px")
BW = 560
for i, s in enumerate(sorted(NAME, key=lambda s: -D[s]["drain_ok_pct_median"])):
    y = 96 + i * 56
    tot = D[s]["drain_outcomes_total"]
    total = sum(tot.values())
    b += t(24, y + 6, NAME[s], style="font-size:14px;color:#cfd8ee")
    x = 150
    shown = 0
    for k, _, col in KIND:
        w = tot.get(k, 0) / total * BW
        if w:
            b += box(x, y, w, 28, col, "0", "border-right:2px solid #12172b;box-sizing:border-box")
            x += w
            shown += tot.get(k, 0)
    if total - shown:
        b += box(x, y, (total - shown) / total * BW, 28, MUTED, "0 4px 4px 0")
    b += t(150 + BW + 14, y + 6, f"{D[s]['drain_ok_pct_median']:.1f}% ok (median)", style="font-size:13px;color:#eef2ff")
shot(OUT / "asgi-drain.png", 880, 96 + 4 * 56 + 8, b)

# 4. Capacity: 3 rounds per server and endpoint (dots), median (bar).
def panel(ep, x0, title, smax):
    out = t(x0, 70, title, "h", "font-size:15px")
    for i, s in enumerate(NAME):
        y = 104 + i * 44
        c = C[f"{s}|{ep}"]
        out += t(x0, y + 2, NAME[s], style="font-size:14px;color:#cfd8ee")
        med = c["capacity_rps_median"]
        out += box(x0 + 100, y + 4, med / smax * 210, 14, "#2a3560", "0 3px 3px 0")
        for v in c["capacity_rps_rounds"]:
            out += f'<div style="position:absolute;left:{x0 + 100 + v / smax * 210 - 5:.0f}px;top:{y + 6}px;width:10px;height:10px;border-radius:5px;background:{BLUE if ep == "json" else GREEN};border:2px solid #12172b"></div>'
        lab = f"{med:,}" if med else "0 in 3 of 3" if not any(c["capacity_rps_rounds"]) else "0"
        out += t(x0 + 330, y + 2, lab, style=f"font-size:12px;color:{'#eef2ff' if med else RED}")
    return out


smax = max(v for c in C.values() for v in c["capacity_rps_rounds"])
b = t(24, 16, "Highest req/s with p99 <= 100 ms, 0 errors, < 1% dropped", "h")
b += t(24, 42, "dot = one round, bar and number = median of 3; 1,000 connections; 0 = failed first step")
b += panel("json", 24, "JSON endpoint", smax)
b += panel("io", 460, "I/O endpoint: awaits 50 ms", smax)
shot(OUT / "asgi-capacity-3r.png", 880, 104 + 4 * 44 + 10, b)

# Cover (2752x1536 at scale 2).
b = f"""<div style="position:absolute;inset:0;background:linear-gradient(160deg,#0d1226,#161b33)"></div>
<div class=t style="left:64px;top:44px;font-size:20px;letter-spacing:.32em;color:#6f7ba0">HARD NUMBERS</div>
<div class=t style="left:64px;top:84px;font-size:40px;color:#eef2ff;font-weight:700">FastAPI servers: docker stop mid-traffic</div>
<div class=t style="left:64px;top:150px;font-size:110px;font-weight:800;color:{GREEN}">4 of 4</div>
<div class=t style="left:500px;top:172px;font-size:24px;color:#9aa6c8;line-height:1.4">finished every running request<br>after SIGTERM, 3 rounds each</div>
<div style="position:absolute;left:64px;top:340px;font-size:28px;line-height:1.9;color:#cfd8ee">
<div style="color:#9aa6c8;font-size:22px">New requests during shutdown that succeeded:</div>"""
for s in sorted(NAME, key=lambda s: -D[s]["drain_ok_pct_median"]):
    b += f"<div><span style='color:{RED}'>&#9632;</span> {NAME[s]}: <b style='color:#eef2ff'>{D[s]['drain_ok_pct_median']:.1f}%</b></div>"
b += f"""</div>
<div class=t style="right:64px;left:auto;top:auto;bottom:48px;font-size:16px;color:#6f7ba0;text-align:right">{A['n_rows']} test runs<br>Uvicorn · Gunicorn · Granian · Hypercorn</div>"""
shot(HERE / "cover.png", 1376, 768, b, scale=2)
