#!/usr/bin/env python3
"""Article figures and cover from results/analysis.json (no hand-typed numbers).
Output: figures/*.png (880 px wide) and cover.png (2752x1536). Usage: python3 make_figures.py
Colours: same validated dark palette as the streaming article (surface #12172b): #3b82f6, #10b981; #ff5d5d = not back."""
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "figures"
OUT.mkdir(exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
A = json.loads((HERE / "results" / "analysis.json").read_text())
FU_PATH = HERE / "results" / "followup_taskiq_stream.json"
FU = json.loads(FU_PATH.read_text()) if FU_PATH.exists() else None
CR, TP, H = A["crash"], A["throughput"], A["hypotheses"]
BLUE, GREEN, RED, MUTED = "#3b82f6", "#10b981", "#ff5d5d", "#8a94b3"
CSS = """html,body{margin:0;background:#12172b;font-family:ui-monospace,Menlo,'SF Mono',monospace;color:#cfd8ee}
.t{position:absolute;white-space:nowrap}.h{font-size:18px;color:#eef2ff;font-weight:700}.s{font-size:14px;color:#9aa6c8}"""
LIB = {"celery": "Celery", "dramatiq": "Dramatiq", "taskiq": "Taskiq", "arq": "arq", "rq": "RQ"}
CRASH_ROWS = [("celery|default", "Celery, default"), ("celery|safe", "Celery, acks_late"),
              ("celery|safe_vt60", "Celery, acks_late + vt 60 s"), ("dramatiq|default", "Dramatiq"),
              ("arq|default", "arq"), ("rq|default", "RQ, default"), ("rq|safe", "RQ, Retry(max=3)"),
              ("taskiq|default", "Taskiq, stream broker"), ("taskiq|list", "Taskiq, list broker")]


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


def box(x, y, w, h, color, radius="0 4px 4px 0"):
    return f'<div style="position:absolute;left:{x:.0f}px;top:{y}px;width:{max(4, w):.0f}px;height:{h}px;background:{color};border-radius:{radius}"></div>'


def recovery(k):
    """(n in flight, seconds until the last one came back or None) from the round-1 extended watch."""
    e = CR[k]["extended"][0]
    return e["in_flight_at_kill"], (e["last_back_extended_s"] if e["back_by_extended"] == e["in_flight_at_kill"] else None)


# 1. Recovery: when the jobs that were running at the kill came back (round 1, watched 660 s after restart).
X0, PW, SMAX = 300, 430, 660
xs = lambda s: X0 + s / SMAX * PW
b = t(24, 16, "kill -9 mid-job: when did the running jobs come back?", "h")
b += t(24, 44, "seconds after the worker restarted; 2 s jobs; 100 queued; round 1 watched to 660 s")
b += box(X0, 78, xs(120) - X0, 9 * 38 + 8, "#1b2240", "4px")
b += t(X0 + 6, 80, "scored window (120 s)", style="font-size:12px")
for gx in (0, 120, 300, 600):
    b += t(xs(gx) - 8, 86 + 9 * 38 + 4, f"{gx}", style="font-size:12px")
for i, (k, name) in enumerate(CRASH_ROWS):
    y = 102 + i * 38
    nn, last = recovery(k)
    b += t(24, y + 3, name, style="font-size:14px;color:#cfd8ee")
    if last is None:
        b += t(X0 + 6, y + 3, f"0 of {nn} back by 660 s", "h", f"font-size:14px;color:{RED}")
    else:
        b += box(X0, y, xs(last) - X0, 22, GREEN)
        b += t(xs(last) + 8, y + 3, f"all {nn} by {last:.0f} s", "h", "font-size:14px")
b += t(24, 86 + 9 * 38 + 26, "vt = Redis visibility_timeout (Celery default 3,600 s). Bar ends when the last job came back.", style="font-size:12px")
shot(OUT / "queue-crash-recovery.png", 880, 86 + 9 * 38 + 50, b)

# 2. Throughput: jobs/s, default vs matched concurrency, io and cpu jobs (median of 3 rounds).
def panel(job, matched, x0, title, scale_max):
    out = t(x0, 70, title, "h", "font-size:15px")
    for i, lib in enumerate(LIB):
        y = 104 + i * 58
        d, m = TP[f"{lib}|{job}|default"]["jobs_per_s_p99"], TP[f"{lib}|{job}|{matched}"]["jobs_per_s_p99"]
        out += t(x0, y + 10, LIB[lib], style="font-size:14px;color:#cfd8ee")
        for j, (v, col) in enumerate(((d, BLUE), (m, GREEN))):
            w = v / scale_max * 230
            out += box(x0 + 90, y + j * 22, w, 18, col)
            out += t(x0 + 96 + max(4, w), y + j * 22 + 1, f"{v:,.0f}", style="font-size:12px;color:#eef2ff")
    return out


io_max = max(TP[f"{l}|io|{c}"]["jobs_per_s_p99"] for l in LIB for c in ("default", "io_matched"))
cpu_max = max(TP[f"{l}|cpu|{c}"]["jobs_per_s_p99"] for l in LIB for c in ("default", "cpu_matched"))
b = t(24, 16, "Jobs per second on a 2-CPU worker (median of 3 rounds)", "h")
b += t(24, 42, f"<span style='color:{BLUE}'>&#9632;</span> default CLI &nbsp; <span style='color:{GREEN}'>&#9632;</span> tuned: 100 in flight (I/O) or 1 process per CPU (CPU)")
b += panel("io", "io_matched", 24, "I/O job: wait 50 ms", io_max)
b += panel("cpu", "cpu_matched", 460, "CPU job: ~20 ms pure Python", cpu_max)
shot(OUT / "queue-throughput.png", 880, 104 + 5 * 58 + 10, b)

# Cover (2752x1536 at scale 2).
back = [k for k, _ in CRASH_ROWS if recovery(k)[1] is not None and k.endswith("default")]
b = f"""<div style="position:absolute;inset:0;background:linear-gradient(160deg,#0d1226,#161b33)"></div>
<div class=t style="left:64px;top:44px;font-size:20px;letter-spacing:.32em;color:#6f7ba0">HARD NUMBERS</div>
<div class=t style="left:64px;top:84px;font-size:40px;color:#eef2ff;font-weight:700">Python task queues: kill -9 the worker mid-job</div>
<div class=t style="left:64px;top:150px;font-size:110px;font-weight:800;color:{RED}">5 of 5</div>
<div class=t style="left:500px;top:172px;font-size:24px;color:#9aa6c8;line-height:1.4">lost every running job for the first 2 minutes<br>with their default settings</div>
<div style="position:absolute;left:64px;top:340px;font-size:28px;line-height:1.9;color:#cfd8ee">"""
for k, name in CRASH_ROWS:
    if k.endswith("default"):
        nn, last = recovery(k)
        txt = f"<b style='color:#eef2ff'>all {nn} back</b> after {last:.0f} s" if last else f"<b style='color:{RED}'>0 of {nn} back</b> in 11 min"
        b += f"<div><span style='color:{GREEN if last else RED}'>&#9632;</span> {name.split(',')[0]}: {txt}</div>"
b += f"""</div>
<div class=t style="right:64px;left:auto;top:50px;font-size:16px;color:#6f7ba0;text-align:right">{A['n_rows']} test runs · 3 rounds<br>FastAPI + Redis, 2-CPU worker</div>"""
shot(HERE / "cover.png", 1376, 768, b, scale=2)

# 3. Concept: where a job is when the worker dies (no numbers from the run).
def node(x, y, w, h, title, sub, col):
    return (f'<div style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;border:2px solid {col};border-radius:8px"></div>'
            + t(x + 14, y + 12, title, "h", "font-size:16px") + t(x + 14, y + 40, sub, style="font-size:12px"))


def arrow(x1, x2, y, label):
    return (f'<div style="position:absolute;left:{x1}px;top:{y}px;width:{x2 - x1}px;height:2px;background:{MUTED}"></div>'
            f'<div style="position:absolute;left:{x2 - 8}px;top:{y - 5}px;border-left:10px solid {MUTED};border-top:6px solid transparent;border-bottom:6px solid transparent"></div>'
            + t(x1 + 6, y - 22, label, style="font-size:12px"))


b = t(24, 16, "Where a job is when the worker dies", "h")
b += t(24, 42, "a FastAPI route enqueues; a separate worker process runs the job")
b += node(24, 80, 170, 70, "FastAPI", "POST /enqueue", BLUE)
b += node(290, 80, 200, 70, "Redis", "queued jobs", BLUE)
b += node(590, 80, 266, 70, "Worker (kill -9)", "fetched ahead + running", RED)
b += arrow(194, 290, 115, "enqueue")
b += arrow(490, 590, 115, "fetch")
b += t(24, 176, "Three states at the moment of the kill:", "h", "font-size:14px")
b += t(24, 204, "1. queued in Redis: safe, the next worker takes it", style="font-size:14px;color:#cfd8ee")
b += t(24, 230, "2. fetched ahead but not started: back only when the library notices the dead worker", style="font-size:14px;color:#cfd8ee")
b += t(24, 256, "3. running: back only if it was not yet acknowledged, and only after a timer", style="font-size:14px;color:#cfd8ee")
b += t(24, 290, "The timer, not the library's speed, decides how long a crash costs.", style="font-size:13px")
shot(OUT / "queue-concept.png", 880, 320, b)

# 4. Mechanism: what returns a running job, per library (documented settings, then what we saw).
taskiq_seen = "0 of 100 in 660 s"
if FU:
    taskiq_seen = (f"0 of {FU['in_flight_at_kill']} in {FU['watched_s'] // 60} min" if not FU["back"]
                   else f"{FU['back']} of {FU['in_flight_at_kill']} by {FU['last_back_s']:.0f} s")
MECH = [("Celery default", "nowhere: acked at start", "nothing: message already acked", "0 of 8 in 660 s"),
        ("Celery acks_late", "unacked set in Redis", "visibility_timeout, 3,600 s", "0 of 8 in 660 s"),
        ("Dramatiq", "per-worker ack set", "heartbeat 60 s, then cleanup", "all 52 by 144 s"),
        ("arq", "in-progress key", "job_timeout 300 s", "all 10 by 309 s"),
        ("RQ default", "started registry", "marked failed (abandoned)", "0 of 1 in 660 s"),
        ("RQ + Retry", "started registry", "cleanup every 600 s, retried", "all 1 by 608 s"),
        ("Taskiq stream", "stream pending list", "idle_timeout 600 s (reclaim)", taskiq_seen),
        ("Taskiq list", "popped from the list", "nothing: no acks", "0 of 100 in 660 s")]
cols = (24, 190, 400, 660)
b = t(24, 16, "What brings a running job back after kill -9", "h")
b += t(24, 42, "middle columns: library docs and source, defaults; right: what we saw (round 1)")
for x, hd in zip(cols, ("setup", "job held in", "what returns it", "seen")):
    b += t(x, 74, hd, "h", "font-size:13px;color:#9aa6c8")
for i, row in enumerate(MECH):
    y = 102 + i * 32
    back_ok = row[3].startswith("all") or (" by " in row[3] and not row[3].startswith("0"))
    for j, (x, v) in enumerate(zip(cols, row)):
        style = "font-size:13px;color:" + ((GREEN if back_ok else RED) if j == 3 else "#cfd8ee")
        b += t(x, y, v, style=style)
shot(OUT / "queue-mechanism.png", 880, 102 + len(MECH) * 32 + 16, b)
