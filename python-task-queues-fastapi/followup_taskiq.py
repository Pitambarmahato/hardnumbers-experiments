#!/usr/bin/env python3
"""Follow-up (not pre-registered, not scored): after a kill -9, do Taskiq RedisStreamBroker jobs come back
if we watch for 30 min instead of 11? Same crash procedure as run.py crash(). Output: results/followup_taskiq_stream.json"""
import json, time
import run as R

WATCH = 1800
R.guard(); R.up(); R.flush()
R.enqueue("taskiq", "long", 100, "default")
t0 = time.time(); R.start_worker("taskiq", "default", "default")
while int(R.rcli("hnq-ledger", "HLEN", "starts")) < 1 and time.time() - t0 < 60:
    time.sleep(0.1)
time.sleep(1.0)
R.sh(["docker", "kill", "-s", "KILL", "hnq-worker"]); t_kill = time.time()
in_flight = sorted(set(R.hgetall("starts")) - set(R.hgetall("runs")))
time.sleep(2.0); R.sh(["docker", "start", "hnq-worker"]); t_restart = time.time()
back, samples = {}, []
while time.time() - t_restart < WATCH and len(back) < len(in_flight):
    time.sleep(10)
    runs_at = R.hgetall("runs_at")
    for j in in_flight:
        if j not in back and j in runs_at:
            back[j] = round(float(runs_at[j]) - t_restart, 1)
    samples.append({"t_s": round(time.time() - t_restart), "back": len(back),
                    "xpending": int(R.rcli("hnq-redis", "XPENDING", "taskiq", "taskiq").split()[0])})
runs = R.hgetall("runs")
out = {"in_flight_at_kill": len(in_flight), "watched_s": round(time.time() - t_restart), "back": len(back),
       "first_back_s": min(back.values()) if back else None, "last_back_s": max(back.values()) if back else None,
       "ran_twice": sum(1 for v in runs.values() if int(v) > 1), "pending_at_end": samples[-1]["xpending"] if samples else None,
       "samples": samples[::6], "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
R.sh(["docker", "rm", "-f", "hnq-worker"], check=False)
(R.RES / "followup_taskiq_stream.json").write_text(json.dumps(out, indent=1))
print(json.dumps({k: v for k, v in out.items() if k != "samples"}))
