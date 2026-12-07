#!/usr/bin/env python3
"""Markdown tables from results/results.json: median rps, spread, p99, memory, hypothesis ratios."""
import collections, json, statistics as s, sys
d = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "results/results.json"))
r = d["results"]
S = ["gil-1", "jit-1", "ft-1", "gil-4", "jit-4"]
T = ["json", "validate", "db", "cpu-def", "cpu-async"]
g = collections.defaultdict(list)
for x in r:
    g[(x["provider"], x["task_id"], x["concurrency"])].append(x)
med = lambda k, f="rps": s.median(v[f] for v in g[k])
cv = lambda k: 100 * s.pstdev([v["rps"] for v in g[k]]) / s.mean(v["rps"] for v in g[k])
print(f"{len(r)} runs, errors>0: {sum(x['error_rate'] > 0 for x in r)}\n")
for f, title in (("rps", "median requests/s (cv %)"), ("p99_ms", "median p99 ms"), ("rss_mib", "median memory MiB after run")):
    for c in (10, 50, 200):
        print(f"### {title}, concurrency {c}\n\n| task | " + " | ".join(S) + " |\n|---|" + "---|" * len(S))
        for t in T:
            cells = [f"{med((x, t, c), f):.0f}" + (f" ({cv((x, t, c)):.1f})" if f == "rps" else "") for x in S]
            print(f"| {t} | " + " | ".join(cells) + " |")
        print()
def ratio(a, b, t, c): return med((a, t, c)) / med((b, t, c))
print("### Hypothesis ratios (c = 10 / 50 / 200)\n")
rows = [("H1 ft-1 / gil-1, cpu-def (>=2.5)", "ft-1", "gil-1", "cpu-def"), ("H2 ft-1 / gil-1, cpu-async (<=1.05)", "ft-1", "gil-1", "cpu-async"),
        ("H3 jit-1 / gil-1, cpu-def (>=1.2)", "jit-1", "gil-1", "cpu-def"), ("H3 jit-1 / gil-1, cpu-async (>=1.2)", "jit-1", "gil-1", "cpu-async"),
        ("H4 jit-1 / gil-1, json (0.9-1.1)", "jit-1", "gil-1", "json"), ("H4 jit-1 / gil-1, validate", "jit-1", "gil-1", "validate"),
        ("H4 jit-1 / gil-1, db", "jit-1", "gil-1", "db"), ("H5 gil-4 / ft-1, cpu-def (>1)", "gil-4", "ft-1", "cpu-def"),
        ("H6 ft-1 / gil-1, json (<=0.95)", "ft-1", "gil-1", "json")]
for name, a, b, t in rows:
    print(f"- {name}: " + " / ".join(f"{ratio(a, b, t, c):.2f}" for c in (10, 50, 200)))
print("\n### Odd repeats (more than 15% from the group median)\n")
for k, v in sorted(g.items()):
    m = s.median(x["rps"] for x in v)
    odd = [(x["run"], x["rps"]) for x in v if abs(x["rps"] - m) / m > 0.15]
    if odd: print(f"- {k}: median {m:.0f}, odd {odd}")
