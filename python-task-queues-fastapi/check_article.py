#!/usr/bin/env python3
"""Check the article draft against results/analysis.json: every expected figure must appear in the draft.
Usage: python3 check_article.py <draft.md>"""
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

HERE = Path(__file__).parent
A = json.loads((HERE / "results" / "analysis.json").read_text())
FP = HERE / "results" / "followup_taskiq_stream.json"
FU = json.loads(FP.read_text()) if FP.exists() else None
md = Path(sys.argv[1]).read_text()
TP, CR, API, H = A["throughput"], A["crash"], A["api"], A["hypotheses"]
q = lambda x, p: Decimal(str(x)).quantize(Decimal(p), ROUND_HALF_UP)
n = lambda x: f"{int(q(x, '1')):,}"
f1 = lambda x: str(q(x, "0.1"))
f2 = lambda x: str(q(x, "0.01"))
tp = lambda x: n(x) if x >= 100 else f1(x)  # table rule: >= 100 as integers, below with one decimal
exp = {}

# throughput table
LIB = {"celery": "Celery", "dramatiq": "Dramatiq", "taskiq": "Taskiq", "arq": "arq", "rq": "RQ"}
for k, name in LIB.items():
    v = [TP[f"{k}|{j}|{c}"]["jobs_per_s_p99"] for j, c in (("io", "default"), ("io", "io_matched"), ("cpu", "default"), ("cpu", "cpu_matched"))]
    exp[f"tp row {k}"] = f"| {name} | " + " | ".join(tp(x) for x in v) + " |"
spread = {k: (v["range"][1] - v["range"][0]) / v["jobs_per_s_p99"] * 100 for k, v in TP.items()}
worst = max(spread, key=spread.get)
assert worst == "arq|cpu|cpu_matched" and all(x < 7 for k, x in spread.items() if k != worst)
exp["spread"] = f"tuned arq on CPU jobs ({n(spread[worst])}%)"
exp["H4 default"] = f"Taskiq ran {f1(H['H4']['default_ratio'])}x Celery's I/O jobs"
exp["H4 matched"] = f"Taskiq ran {f2(H['H4']['matched_ratio'])}x Celery"
exp["H5"] = f"ran {f2(H['H5']['taskiq_over_celery'])}x Celery's jobs per second and arq {f2(H['H5']['arq_over_celery'])}x"
two = [TP[k]["jobs_per_s_p99"] for k in ("celery|cpu|cpu_matched", "dramatiq|cpu|cpu_matched", "taskiq|cpu|default", "taskiq|cpu|cpu_matched")]
exp["two-proc range"] = f"between {f1(min(two))} and {f1(max(two))}"
exp["rq two"] = f"RQ's two workers reached {f1(TP['rq|cpu|cpu_matched']['jobs_per_s_p99'])}"
exp["arq max_jobs"] = f"it reached {n(TP['arq|io|io_matched']['jobs_per_s_p99'])}"
exp["celery io default"] = f"managed {n(TP['celery|io|default']['jobs_per_s_p99'])} jobs/s"
exp["dramatiq tail"] = f"finished {n(TP['dramatiq|io|io_matched']['tail_after_p99_max_s'])} s later"
assert TP["dramatiq|io|io_matched"]["duplicates"] == 1

# crash table
def ext(k):
    return CR[k]["extended"][0]
ROWS = [("celery|default", "Celery, default"), ("celery|safe", "Celery, acks_late"),
        ("celery|safe_vt60", "Celery, acks_late + visibility_timeout 60 s"), ("dramatiq|default", "Dramatiq"),
        ("arq|default", "arq"), ("rq|default", "RQ, default"), ("rq|safe", "RQ, Retry(max=3)"),
        ("taskiq|default", "Taskiq, stream broker (default)"), ("taskiq|list", "Taskiq, list broker")]
for k, name in ROWS:
    c, e = CR[k], ext(k)
    assert len(set(c["in_flight"])) == 1
    last = f"{n(e['last_back_extended_s'])} s" if e["back_by_extended"] == e["in_flight_at_kill"] else "never"
    exp[f"crash row {k}"] = (f"| {name} | {c['in_flight'][0]} | {', '.join(str(x) for x in c['lost_in_120s'])} | "
                             f"{e['back_by_extended']} of {e['in_flight_at_kill']} | {last} |")
    assert sum(c["ran_twice"]) == 0 and e["ran_twice_extended"] == 0
d = CR["dramatiq|default"]["not_started_not_done_120s"]
exp["dramatiq fetched"] = f"{min(d)} to {max(d)} more jobs"
exp["celery prefetched"] = f"The {CR['celery|default']['not_started_not_done_120s'][0]} jobs that each run had fetched"
assert 100 - ext("celery|default")["completed_total_extended"] - 8 == 32
exp["vt60 all rounds"] = "all 8 came back in all three rounds" if CR["celery|safe_vt60"]["back_in_120s"] == [8, 8, 8] else "MISMATCH"
assert H["H1"]["libs_losing_ge_1pct"] == 5 and H["H2"]["celery_safe_back_within_120s_pct_median"] == 0

# API table
NAME = {"celery": "Celery `.delay()`", "dramatiq": "Dramatiq `.send()`", "taskiq": "Taskiq `await .kiq()`",
        "arq": "arq `await enqueue_job()`", "rq": "RQ `enqueue()`"}
for k, name in NAME.items():
    a, b = API[f"{k}|100"], API[f"{k}|500"]
    exp[f"api row {k}"] = f"| {name} | {f2(a['p50_ms'])} ms | {f2(a['p99_ms'])} ms | {f2(b['p50_ms'])} ms | {f2(b['p99_ms'])} ms |"
    assert b["p50_ms"] < a["p50_ms"] and b["p99_ms"] < a["p99_ms"]  # "lower at 500 for every library"
p99s = [API[f"{k}|500"]["p99_ms"] for k in NAME]
assert max(p99s) - min(p99s) < 0.25
exp["H3"] = f"p99 of {f2(H['H3']['celery_over_taskiq_p99_at_500'])}x Taskiq's"
exp["arq outlier"] = f"{n(API['arq|500']['p99_range'][1])} ms p99 at 500 req/s"
bg = {k: API[f"bg|{k}"] for k in ("none", "io", "cpu")}
exp["bg io"] = f"`/health` stayed at {f2(bg['io']['health_p99_ms'])} ms p99 ({f2(bg['none']['health_p99_ms'])} ms with no background job)"
exp["bg cpu"] = f"rose to {n(bg['cpu']['health_p50_ms'])} ms median and {n(bg['cpu']['health_p99_ms'])} ms p99"
exp["faq bg"] = f"({f2(bg['io']['health_p99_ms'])} ms p99 on `/health`)"

exp["runs"] = f"{A['n_rows']} runs in total"
V = A["versions"]
for pkg, label in (("celery", "Celery / kombu"), ("dramatiq", "Dramatiq"), ("rq", "RQ")):
    exp[f"ver {pkg}"] = f"| {label} | {V[pkg]}"
exp["ver taskiq"] = f"| Taskiq / taskiq-redis | {V['taskiq']} / {V['taskiq-redis']} |"
exp["ver fastapi"] = f"FastAPI {V['fastapi']} on uvicorn {V['uvicorn']}"
exp["ver redis"] = f"redis {V['redis-server']}"
exp["ver arq"] = f"| arq | {V['arq']}"
exp["ver k6"] = f"k6 {V['k6']}"

# key findings + FAQ restatements
g = lambda k: TP[k]["jobs_per_s_p99"]
order = sorted(LIB, key=lambda k: -g(f"{k}|io|default"))
exp["kf io default"] = ", ".join(f"{LIB[k]} {tp(g(f'{k}|io|default'))}" for k in order)
top3 = sorted(("dramatiq", "celery", "taskiq"), key=lambda k: -g(f"{k}|io|io_matched"))
exp["kf io tuned"] = ", ".join(f"{LIB[k]} {tp(g(f'{k}|io|io_matched'))}" for k in top3)
exp["kf api range"] = f"between {f2(min(p99s))} ms and {f2(max(p99s))} ms"
exp["kf bg"] = f"from {f2(bg['none']['health_p99_ms'])} ms to {n(bg['cpu']['health_p99_ms'])} ms"
exp["kf dramatiq"] = f"all {ext('dramatiq|default')['in_flight_at_kill']} running jobs after {n(ext('dramatiq|default')['last_back_extended_s'])} s"
exp["kf arq"] = f"arq all {ext('arq|default')['in_flight_at_kill']} after {n(ext('arq|default')['last_back_extended_s'])} s"
exp["kf vt60"] = f"the last after {n(ext('celery|safe_vt60')['last_back_extended_s'])} s"
exp["faq dramatiq celery"] = f"{n(g('dramatiq|io|io_matched'))} and {n(g('celery|io|io_matched'))} jobs/s"
exp["ver redis-server major"] = "Redis " + ".".join(V["redis-server"].split(".")[:2])

if FU:
    exp["followup"] = f"watched the stream broker for {FU['watched_s'] // 60} minutes"

missing = {k: v for k, v in exp.items() if v not in md}
for k, v in missing.items():
    print(f"MISSING {k}: {v!r}")
if "TASKIQ_FOLLOWUP" in md:
    print("PLACEHOLDER TASKIQ_FOLLOWUP still in draft")
print(f"{len(exp) - len(missing)}/{len(exp)} expected figures found")
sys.exit(1 if missing or "TASKIQ_FOLLOWUP" in md else 0)
