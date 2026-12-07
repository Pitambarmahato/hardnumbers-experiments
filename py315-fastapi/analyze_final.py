#!/usr/bin/env python3
"""Final tables: median rps per group. A group uses the clean AC rerun (results/rerun.json, 5 repeats) when it exists,
otherwise the first full run (results/results.json). Writes results/final.json and results/final-tables.md."""
import collections, json, statistics as s
a = json.load(open("results/results.json"))["results"]
b = json.load(open("results/rerun.json"))["results"]
b += [x for x in json.load(open("results/rerun-attempt1-partial.json"))["results"]
      if (x["provider"], x["task_id"], x["concurrency"]) == ("gil-1", "cpu-async", 10) and x["power"] == "AC"]
S = ["gil-1", "jit-1", "ft-1", "gil-4", "jit-4"]; T = ["json", "validate", "db", "cpu-def", "cpu-async"]; C = (10, 50, 200)
def grp(rows):
    g = collections.defaultdict(list)
    for x in rows: g[(x["provider"], x["task_id"], x["concurrency"])].append(x)
    return g
ga, gb = grp(a), grp(b)
F = {}
for k in ga:
    src, rows = ("rerun", gb[k]) if k in gb else ("run1", ga[k])
    r = [x["rps"] for x in rows]
    F[k] = {"rps": s.median(r), "cv": 100 * s.pstdev(r) / s.mean(r), "p99": s.median(x["p99_ms"] for x in rows),
            "mib": s.median(x["rss_mib"] for x in rows), "src": src, "n": len(r)}
json.dump({"|".join(map(str, k)): v for k, v in F.items()}, open("results/final.json", "w"), indent=1)
out = []
for c in C:
    out += [f"### Median requests/s, concurrency {c} (r = clean rerun, * = first run only)\n", "| test | " + " | ".join(S) + " |", "|---|" + "---|" * len(S)]
    for t in T: out.append(f"| {t} | " + " | ".join(f"{F[(x,t,c)]['rps']:,.0f}{'r' if F[(x,t,c)]['src']=='rerun' else '*' if x.endswith('4') else ''}" for x in S) + " |")
    out.append("")
rt = lambda x, y, t, c: F[(x, t, c)]["rps"] / F[(y, t, c)]["rps"]
out.append("### Ratios at concurrency 10 / 50 / 200\n")
for name, x, y, t in [("H1 ft-1 / gil-1 cpu-def", "ft-1", "gil-1", "cpu-def"), ("H2 ft-1 / gil-1 cpu-async", "ft-1", "gil-1", "cpu-async"),
        ("H3 jit-1 / gil-1 cpu-def", "jit-1", "gil-1", "cpu-def"), ("H3 jit-1 / gil-1 cpu-async", "jit-1", "gil-1", "cpu-async"),
        ("H4 jit-1 / gil-1 json", "jit-1", "gil-1", "json"), ("H4 jit-1 / gil-1 validate", "jit-1", "gil-1", "validate"), ("H4 jit-1 / gil-1 db", "jit-1", "gil-1", "db"),
        ("H5 gil-4 / ft-1 cpu-def", "gil-4", "ft-1", "cpu-def"), ("H6 ft-1 / gil-1 json", "ft-1", "gil-1", "json"),
        ("jit-4 / gil-4 cpu-def", "jit-4", "gil-4", "cpu-def"), ("jit-4 / gil-4 validate", "jit-4", "gil-4", "validate")]:
    out.append(f"- {name}: " + " / ".join(f"{rt(x,y,t,c):.2f}" for c in C))
out += ["", "### Median p99 ms, concurrency 50\n", "| test | " + " | ".join(S) + " |", "|---|" + "---|" * len(S)]
for t in T: out.append(f"| {t} | " + " | ".join(f"{F[(x,t,50)]['p99']:.1f}" for x in S) + " |")
out += ["", "### Median memory MiB, concurrency 50\n", "| test | " + " | ".join(S) + " |", "|---|" + "---|" * len(S)]
for t in T: out.append(f"| {t} | " + " | ".join(f"{F[(x,t,50)]['mib']:.0f}" for x in S) + " |")
out += ["", "### Groups with spread (cv) over 10%\n"] + [f"- {k}: cv {v['cv']:.1f}% ({v['src']})" for k, v in sorted(F.items()) if v["cv"] > 10]
open("results/final-tables.md", "w").write("\n".join(out) + "\n")
