#!/usr/bin/env python3
"""Article figures, generated from results/final.json (run analyze_final.py first). 880 px wide, dark card."""
import json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

F = json.load(open("results/final.json"))
R = lambda s, t, c=50: F[f"{s}|{t}|{c}"]["rps"]
BG, FG, MUTE = "#1b1f27", "#e8eaed", "#9aa0a6"
BLUE, ORANGE, GREEN, GRAY = "#6ea8fe", "#f4a259", "#7bd88f", "#5f6672"
plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": FG, "axes.labelcolor": FG, "xtick.color": FG, "ytick.color": FG})

def card(h):
    fig = plt.figure(figsize=(8.8, h), dpi=100, facecolor=BG)
    return fig

def box(ax, x, y, w, h, text, color, fs=10.5, tc=BG):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.0,rounding_size=0.012", fc=color, ec="none"))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=tc, fontweight="bold")

# 1. Concept: why only `def` endpoints gain from free-threading
fig = card(4.2); ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
ax.text(0.03, 0.93, "Why free-threading helped only `def` endpoints", fontsize=13.5, fontweight="bold", va="top")
ax.text(0.03, 0.855, "Free-threaded 3.15.2 vs standard 3.15.2, one process each, 50 connections, median of 5", fontsize=10, color=MUTE, va="top")
ax.text(0.03, 0.74, "async def endpoint", fontsize=11.5, fontweight="bold", color=ORANGE)
box(ax, 0.03, 0.55, 0.30, 0.13, "1 event loop = 1 thread", GRAY, tc=FG)
ax.text(0.36, 0.615, f"{R('ft-1','cpu-async')/R('gil-1','cpu-async'):.2f}x", fontsize=22, fontweight="bold", color=ORANGE, va="center")
ax.text(0.50, 0.615, f"{R('gil-1','cpu-async'):,.0f} to {R('ft-1','cpu-async'):,.0f} req/s\nno gain: the loop runs on one core", fontsize=10.5, color=FG, va="center")
ax.text(0.03, 0.43, "plain def endpoint", fontsize=11.5, fontweight="bold", color=GREEN)
for i in range(4): box(ax, 0.03 + i * 0.076, 0.245, 0.068, 0.12, f"T{i+1}", BLUE, fs=10)
ax.text(0.36, 0.305, f"{R('ft-1','cpu-def')/R('gil-1','cpu-def'):.2f}x", fontsize=22, fontweight="bold", color=GREEN, va="center")
ax.text(0.50, 0.305, f"{R('gil-1','cpu-def'):,.0f} to {R('ft-1','cpu-def'):,.0f} req/s\nthreadpool threads can use several cores", fontsize=10.5, color=FG, va="center")
ax.text(0.03, 0.09, "Gain at 10 / 50 / 200 connections on `def`: " + " / ".join(f"{R('ft-1','cpu-def',c)/R('gil-1','cpu-def',c):.2f}x" for c in (10, 50, 200)), fontsize=10, color=MUTE)
fig.savefig("figures/1-why-def-only.png", facecolor=BG); plt.close(fig)

# 2. Mechanism: the five setups
fig = card(3.9); ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
ax.text(0.03, 0.93, "The five setups, all on CPython 3.15.2", fontsize=13.5, fontweight="bold", va="top")
ax.text(0.03, 0.855, "Same app, same container limits (4 CPUs, 2 GB), one setup running at a time", fontsize=10, color=MUTE, va="top")
rows = [("gil-1", "standard build, 1 process", GRAY), ("jit-1", "standard + PYTHON_JIT=1, 1 process", ORANGE), ("ft-1", "free-threaded build, 1 process", GREEN),
        ("gil-4", "standard build, 4 processes", GRAY), ("jit-4", "standard + PYTHON_JIT=1, 4 processes", ORANGE)]
for i, (n, d, col) in enumerate(rows):
    y = 0.70 - i * 0.14
    box(ax, 0.03, y, 0.15, 0.10, n, col, tc=BG if col != GRAY else FG)
    ax.text(0.21, y + 0.05, d, fontsize=11, va="center")
ax.text(0.03, 0.03, "The free-threaded build has no JIT, so there is no ft + JIT setup.", fontsize=10, color=MUTE)
fig.savefig("figures/2-five-setups.png", facecolor=BG); plt.close(fig)

# 3. Data: speedup over standard, one process each, 50 connections
fig = card(4.4); ax = fig.add_axes([0.09, 0.17, 0.88, 0.58], facecolor=BG)
tasks = [("json", "JSON"), ("validate", "Validation"), ("db", "Database"), ("cpu-def", "CPU, def"), ("cpu-async", "CPU, async def")]
xs = range(len(tasks)); w = 0.36
jit = [R("jit-1", t) / R("gil-1", t) for t, _ in tasks]; ft = [R("ft-1", t) / R("gil-1", t) for t, _ in tasks]
b1 = ax.bar([x - w / 2 for x in xs], jit, w, color=ORANGE, label="JIT"); b2 = ax.bar([x + w / 2 for x in xs], ft, w, color=GREEN, label="Free-threaded")
ax.axhline(1, color=MUTE, lw=1, ls="--")
for bars in (b1, b2):
    for b in bars: ax.text(b.get_x() + b.get_width() / 2, max(b.get_height(), 1.0) + 0.04, f"{b.get_height():.2f}", ha="center", fontsize=10)
ax.set_xticks(list(xs)); ax.set_xticklabels([l for _, l in tasks], fontsize=10.5); ax.set_ylim(0, max(jit + ft) * 1.18)
ax.tick_params(axis="y", labelsize=10); ax.set_ylabel("speed vs standard (1.00 = same)", fontsize=10.5)
for sp in ("top", "right"): ax.spines[sp].set_visible(False)
for sp in ("left", "bottom"): ax.spines[sp].set_color(MUTE)
ax.legend(frameon=False, fontsize=10.5, labelcolor=FG, loc="upper left")
fig.text(0.03, 0.93, "JIT vs free-threading, one process each", fontsize=13.5, fontweight="bold", va="top")
fig.text(0.03, 0.865, "Requests/s relative to standard 3.15.2, 50 connections, median of 5 runs of 30 s", fontsize=10, color=MUTE, va="top")
fig.text(0.03, 0.04, "Free-threaded `CPU, async def` is 0.48x at 10 connections and 1.00x at 50 and 200.", fontsize=10, color=MUTE)
fig.savefig("figures/3-speedup-vs-standard.png", facecolor=BG); plt.close(fig)
