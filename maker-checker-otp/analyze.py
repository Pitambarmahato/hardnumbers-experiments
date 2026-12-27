"""results/runs.jsonl (or argv[1]) -> analysis.json + tables.md. Scores H1-H6 exactly as locked 2026-12-27."""
import json
import statistics as st
import sys
from pathlib import Path

RES = Path(__file__).parent / "results"
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else RES / "runs.jsonl"
rows = [json.loads(l) for l in SRC.read_text().splitlines()]
D = ("naive", "guard", "serializable", "hardened")


def cell(d, t):
    return [r for r in rows if r["design"] == d and r["test"] == t]


A = {}
for d in D:
    one, two, three, four, five = (cell(d, f"T{i}") for i in range(1, 6))
    A[d] = {
        "trials": len(one),
        "T1_pct_multi": 100 * sum(r["executions"] > 1 for r in one) / len(one),
        "T1_executions_median": st.median(r["executions"] for r in one),
        "T1_executions_max": max(r["executions"] for r in one),
        "T2_compared_median": st.median(r["compared"] for r in two),
        "T2_compared_max": max(r["compared"] for r in two),
        "T2_answered_median": st.median(r["outcomes"].get("wrong_code", 0) for r in two),
        "T3_moved_median": st.median(r["moved"] for r in three),
        "T3_moved_max": max(r["moved"] for r in three),
        "T4_mismatch": sum(r["mismatch"] for r in four),
        "T5_ok_per_s": st.median(r["ok_per_s"] for r in five),
        "T5_ok_per_s_all": [r["ok_per_s"] for r in five],
        "T5_error_pct": 100 * st.median(r["error_rate"] for r in five),
    }
n, g, s, h = (A[d] for d in D)


def verdict(held, falsified):
    return "falsified" if falsified else "held" if held else "inconclusive"


H = {}
H["H1"] = verdict(n["T1_pct_multi"] >= 90, n["T1_pct_multi"] < 50)
H["H2"] = verdict(n["T2_compared_median"] >= 25, n["T2_compared_median"] <= 10)
H["H3"] = verdict(min(n["T3_moved_median"], g["T3_moved_median"]) >= 1000, min(n["T3_moved_median"], g["T3_moved_median"]) < 750)
g_multi = any(r["executions"] > 1 for r in cell("guard", "T1"))
H["H4"] = verdict(not g_multi and g["T4_mismatch"] >= 1, g_multi or g["T4_mismatch"] == 0)
s_break = (any(r["executions"] > 1 for r in cell("serializable", "T1")) or s["T2_compared_max"] > 5 or s["T3_moved_max"] > 500)
H["H5"] = verdict(not s_break and s["T5_error_pct"] > 20, s_break or s["T5_error_pct"] < 5)
h_bad = (any(r["executions"] > 1 for r in cell("hardened", "T1")) or h["T2_compared_max"] > 5 or h["T3_moved_max"] > 500 or h["T4_mismatch"] > 0)
drop = 100 * (1 - h["T5_ok_per_s"] / n["T5_ok_per_s"])
H["H6"] = verdict(not h_bad and drop <= 20, h_bad or drop > 35)
out = {"designs": A, "hypotheses": H, "hardened_T5_drop_pct": round(drop, 1), "rows": len(rows)}
(RES / f"{SRC.stem}_analysis.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
