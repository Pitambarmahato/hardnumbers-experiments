#!/usr/bin/env python3
"""Rerun every (server, task, concurrency) group that had a repeat >15% from its median in results.json.
Writes results/rerun.json with a UTC timestamp and power source per run. Original file is not touched."""
import json, statistics as s, subprocess, time, datetime, collections
import run

d = json.load(open(run.HERE / "results" / "results.json"))["results"]
g = collections.defaultdict(list)
for x in d:
    g[(x["provider"], x["task_id"], x["concurrency"])].append(x["rps"])
odd = sorted(k for k, v in g.items() if any(abs(r - s.median(v)) / s.median(v) > 0.15 for r in v))
done = {(x["provider"], x["task_id"], x["concurrency"]) for x in json.load(open(run.HERE / "results" / "rerun-attempt1-partial.json"))["results"]
        if x["power"] == "AC"} if False else set()
prev = collections.defaultdict(list)
for x in json.load(open(run.HERE / "results" / "rerun-attempt1-partial.json"))["results"]:
    prev[(x["provider"], x["task_id"], x["concurrency"])].append(x["power"])
odd = [k for k in odd if prev.get(k, []).count("AC") < 5]  # attempt 1 left these without 5 clean AC repeats
print(len(odd), "groups", flush=True)
power = lambda: "AC" if "AC Power" in subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout else "battery"
out, res = run.HERE / "results" / "rerun.json", []
run.sh("docker", "compose", "up", "-d", "--wait", "postgres")
for server in sorted({k[0] for k in odd}):
    run.sh("docker", "compose", "up", "-d", "--build", "--wait", server)
    for _, task, conc in [k for k in odd if k[0] == server]:
        method, path, body = run.TASKS[task]
        url = f"http://{server}:3000{path}"
        while power() != "AC":  # never time a group on battery
            time.sleep(20)
        run.oha(url, method, body, conc, 10)
        for rep in range(5):
            t0 = time.time()
            r = run.oha(url, method, body, conc, 30)
            wall = round(time.time() - t0, 1)  # far above 30 s means the Mac slept mid-run
            sm, lp, codes = r["summary"], r["latencyPercentiles"], r.get("statusCodeDistribution", {})
            ok, tot = sum(v for k, v in codes.items() if k.startswith("2")), sum(codes.values())
            res.append({"provider": server, "task_id": task, "concurrency": conc, "run": rep + 1, "rps": round(sm["requestsPerSec"], 1),
                        "p99_ms": round(lp["p99"] * 1000, 2), "error_rate": round(1 - ok / tot, 4) if tot else 1.0,
                        "rss_mib": run.rss_mib(server), "power": power(), "wall_s": wall, "utc": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")})
            print(server, task, conc, rep + 1, res[-1]["rps"], res[-1]["power"], flush=True)
            out.write_text(json.dumps({"results": res}, indent=1))
    run.sh("docker", "compose", "stop", server)
run.sh("docker", "compose", "down")
