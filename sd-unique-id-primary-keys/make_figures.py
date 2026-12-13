#!/usr/bin/env python3
"""Article figures and cover from analysis.json (no hand-typed numbers). Output: figures/*.png (880 px wide) and
cover.png (2752x1536). Usage: .venv/bin/python3 make_figures.py"""
import json, os, subprocess
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "figures"; OUT.mkdir(exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
d = json.loads((HERE / "analysis.json").read_text()); V = d["variants"]
COL = {"uuidv4": "#ff5d5d", "uuidv7": "#34d399", "bigint": "#60a5fa", "snowflake": "#a78bfa"}
NAME = {"uuidv4": "UUIDv4", "uuidv7": "UUIDv7", "bigint": "bigint", "snowflake": "Snowflake"}
CSS = """html,body{margin:0;background:#12172b;font-family:ui-monospace,Menlo,'SF Mono',monospace;color:#cfd8ee}
.t{position:absolute;white-space:nowrap}.h{font-size:18px;color:#eef2ff;font-weight:700}.s{font-size:14px;color:#9aa6c8}"""


def shot(path, w, h, body, scale=1):
    html = path.with_suffix(".html")
    html.write_text(f"<!doctype html><meta charset=utf-8><style>{CSS}html,body{{width:{w}px;height:{h}px;overflow:hidden;position:relative}}</style>{body}")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={scale}",
                    f"--window-size={w},{h}", f"--screenshot={path}", "file://" + str(html)], capture_output=True, timeout=90)
    html.unlink()
    print("wrote", path, path.stat().st_size // 1024, "KB")


def t(x, y, txt, cls="s", style=""):
    return f'<div class=t style="left:{x}px;top:{y}px;{style}"><span class={cls}>{txt}</span></div>'


# 1. Where keys land: random leaf pages vs the right-most leaf page (mechanism; numbers: S4 WAL per row).
w4, w7 = V["uuidv4"]["s4_wal_bytes_per_row"], V["uuidv7"]["s4_wal_bytes_per_row"]
b = t(24, 16, "Where a new primary key lands in the B-tree index", "h")
svg = ['<svg width="880" height="330" style="position:absolute;left:0;top:0">']
for side, (x0, title, color, hits) in enumerate([(30, "UUIDv4: random", COL["uuidv4"], [1, 4, 6, 9]),
                                                  (470, "UUIDv7 / bigint: ordered", COL["uuidv7"], [9])]):
    svg.append(f'<text x="{x0}" y="70" fill="{color}" font-size="16" font-weight="700" font-family="Menlo">{title}</text>')
    svg.append(f'<rect x="{x0 + 150}" y="90" width="80" height="26" rx="3" fill="#232a4a"/>')
    for i in range(10):
        lx = x0 + i * 38
        svg.append(f'<line x1="{x0 + 190}" y1="116" x2="{lx + 16}" y2="170" stroke="#2a3355"/>')
        svg.append(f'<rect x="{lx}" y="170" width="32" height="26" rx="3" fill="{color if i in hits else "#232a4a"}"/>')
    for i in hits:
        svg.append(f'<text x="{x0 + i * 38 + 16}" y="160" fill="{color}" font-size="18" text-anchor="middle" font-family="Menlo">&#8595;</text>')
svg.append("</svg>")
b += "".join(svg)
b += t(30, 210, "new keys hit pages all over the index;", style="width:400px")
b += t(30, 230, "after a checkpoint each first hit copies the page")
b += t(30, 250, "into the WAL")
b += t(470, 210, "new keys always hit the right-most page;")
b += t(470, 230, "one page is copied per checkpoint, then filled")
b += t(30, 286, f"WAL per row: {int(w4 + 0.5):,} B", "h", f"color:{COL['uuidv4']}")
b += t(470, 286, f"WAL per row: {int(w7 + 0.5):,} B", "h", f"color:{COL['uuidv7']}")
shot(OUT / "uuidv4-vs-uuidv7-where-keys-land.png", 880, 330, b)

# 2. Insert rate per 1M-row step (S1 medians).
W, H, L, T, PW, PH = 880, 400, 90, 70, 760, 260
top = 320_000
steps = sorted(int(k) for k in V["uuidv4"]["rows_per_s_by_step_median"])
px = lambda k: L + (k - 1) / (steps[-1] - 1) * PW
py = lambda r: T + PH - r / top * PH
svg = [f'<svg width="{W}" height="{H}" style="position:absolute;left:0;top:0">']
for g in range(0, top + 1, 100_000):
    svg.append(f'<line x1="{L}" y1="{py(g):.0f}" x2="{L + PW}" y2="{py(g):.0f}" stroke="#232a4a"/>')
    svg.append(f'<text x="{L - 10}" y="{py(g) + 4:.0f}" fill="#9aa6c8" font-size="12" text-anchor="end" font-family="Menlo">{g // 1000}k</text>')
for k in (1, 5, 10, 15, 20):
    svg.append(f'<text x="{px(k):.0f}" y="{T + PH + 20}" fill="#9aa6c8" font-size="12" text-anchor="middle" font-family="Menlo">{k}M</text>')
cross = d["windows"]["cached_rows_M"][-1] + 0.5  # v4 index passes shared_buffers between these steps
svg.append(f'<line x1="{px(cross):.0f}" y1="{T}" x2="{px(cross):.0f}" y2="{T + PH}" stroke="#6f7ba0" stroke-dasharray="4 4"/>')
svg.append(f'<text x="{px(cross) + 6:.0f}" y="{T + 14}" fill="#9aa6c8" font-size="12" font-family="Menlo">UUIDv4 index &gt; shared_buffers</text>')
for v in V:
    st = V[v]["rows_per_s_by_step_median"]
    pts = " ".join(f"{px(k):.1f},{py(st[str(k)] if str(k) in st else st[k]):.1f}" for k in steps)
    svg.append(f'<polyline points="{pts}" fill="none" stroke="{COL[v]}" stroke-width="3"/>')
svg.append("</svg>")
b = "".join(svg) + t(24, 16, "Insert rate per million rows (median of 5 runs)", "h") + t(24, 42, "rows per second, Postgres 18.7, shared_buffers 128 MB")
for i, v in enumerate(V):
    b += t(560 + (i % 2) * 150, 330 + (i // 2) * 22 + 20, f'<span style="color:{COL[v]}">&#9632;</span> {NAME[v]}')
b += t(24, H - 26, "rows in table")
shot(OUT / "uuidv4-vs-uuidv7-insert-rate.png", W, H, b)

# 3. WAL per row (S4), with the full-page-image share.
b = t(24, 16, "WAL per row at 20M rows (pg_walinspect, median of 4 runs)", "h") + t(24, 44, "bright part: full-page images; faded part: the rest of the WAL")
mx = max(V[v]["s4_wal_bytes_per_row"] for v in V)
for i, v in enumerate(V):
    y = 84 + i * 46; wal = V[v]["s4_wal_bytes_per_row"]; fpi = V[v]["s4_fpi_share"]["median"]; w = max(4, wal / mx * 380)
    b += t(24, y + 4, NAME[v], style="font-size:15px;color:#cfd8ee")
    b += f'<div style="position:absolute;left:150px;top:{y}px;width:{w:.0f}px;height:28px;background:{COL[v]};opacity:.45;border-radius:3px"></div>'
    b += f'<div style="position:absolute;left:150px;top:{y}px;width:{w * fpi:.0f}px;height:28px;background:{COL[v]};border-radius:3px"></div>'
    b += t(160 + w, y + 5, f"{int(wal + 0.5):,} B ({fpi:.0%} full-page images)" if fpi >= 0.01 else f"{int(wal + 0.5):,} B", "h", "font-size:15px")
shot(OUT / "uuidv4-vs-uuidv7-wal-per-row.png", 880, 280, b)

# Cover (2752x1536): the headline ratio and the insert-rate curve.
ratio = V["uuidv7"]["rows_per_s_big"]["median"] / V["uuidv4"]["rows_per_s_big"]["median"]
W, H, L, T, PW, PH = 1376, 768, 64, 430, 1248, 280
px = lambda k: L + (k - 1) / (steps[-1] - 1) * PW
py = lambda r: T + PH - r / top * PH
svg = [f'<svg width="{W}" height="{H}" style="position:absolute;left:0;top:0">']
for v in V:
    st = V[v]["rows_per_s_by_step_median"]
    pts = " ".join(f"{px(k):.1f},{py(st[str(k)] if str(k) in st else st[k]):.1f}" for k in steps)
    svg.append(f'<polyline points="{pts}" fill="none" stroke="{COL[v]}" stroke-width="5"/>')
svg.append("</svg>")
leg = "".join(f'<span style="color:{COL[v]};margin-right:26px">&#9632; {NAME[v]}</span>' for v in V)
b = f"""<div style="position:absolute;inset:0;background:linear-gradient(160deg,#0d1226,#161b33)"></div>{''.join(svg)}
<div class=t style="left:64px;top:44px;font-size:20px;letter-spacing:.32em;color:#6f7ba0">HARD NUMBERS</div>
<div class=t style="left:64px;top:84px;font-size:40px;color:#eef2ff;font-weight:700">UUIDv7 vs UUIDv4 vs bigint in Postgres 18</div>
<div class=t style="left:64px;top:150px;font-size:110px;font-weight:800;color:{COL['uuidv4']}">{ratio:.1f}x</div>
<div class=t style="left:380px;top:172px;font-size:24px;color:#9aa6c8;line-height:1.4;white-space:normal;width:900px">slower inserts with random UUIDv4 keys once the<br>index outgrew memory (13-20M rows, median of 5 runs)</div>
<div class=t style="left:64px;top:300px;font-size:20px;color:#cfd8ee">{leg}</div>
<div class=t style="right:64px;top:50px;left:auto;font-size:16px;color:#6f7ba0;text-align:right">20 runs · 20M rows each<br>insert rate per million rows</div>"""
shot(HERE / "cover.png", W, H, b, scale=2)
