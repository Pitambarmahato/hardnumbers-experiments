# Pre-registration: Python task queues behind FastAPI

Copied from the project plan. Hypotheses locked 2026-12-19 before any data; amendments A1 and A2 written before the full run.

## Question

A FastAPI app hands slow work to a background queue. Five Python task queues share the same Redis and the same jobs: Celery, Dramatiq, Taskiq, arq and RQ, plus FastAPI's built-in `BackgroundTasks` as the no-queue baseline. Questions:
1. **Crash:** when a worker is killed mid-job (`kill -9`, as in an OOM kill or a node loss), how many in-flight jobs are lost or run twice, with each library's default settings and with its documented "safe" settings?
2. **Speed:** jobs per second on I/O-bound jobs and on CPU-bound jobs, with default settings and with concurrency matched across libraries.
3. **The FastAPI side:** how long does the endpoint that enqueues a job take (p50/p99) at a fixed request rate, and what does running the job in `BackgroundTasks` do to the API's own latency?

**Pre-registered hypotheses (LOCKED 2026-12-19 by the user, before any real data; never edit after the run):**
- *Expected (the boring answer every post gives):* Taskiq and arq are fastest because they are async; Celery is slower but the most reliable; `BackgroundTasks` is fine for small jobs.
- *H1 (crash, defaults):* with default settings, at least 3 of the 5 queues lose >= 1% of the jobs that were in flight when the worker was killed (expected losers: Celery default early ack, Taskiq list broker, RQ abandoned jobs). **Falsified if** fewer than 3 queues lose >= 1%.
- *H2 (Celery "safe" on Redis):* Celery with `task_acks_late=True` + `task_reject_on_worker_lost=True` on Redis and the default `visibility_timeout` gets < 10% of the killed jobs back within 120 s of the worker restarting (they come back only after the 1-hour visibility timeout). **Falsified if** >= 90% are back within 120 s.
- *H3 (enqueue from async FastAPI):* calling Celery's synchronous `.delay()` inside an `async def` endpoint gives enqueue p99 >= 3x Taskiq's `await .kiq()` at 500 req/s. **Falsified if** the ratio < 1.5 (1.5-3 = inconclusive).
- *H4 (I/O jobs, 50 ms wait):* with defaults, Taskiq drains >= 5x Celery's jobs/s; with concurrency matched at 100 in-flight jobs per worker, the gap shrinks to < 2x. **Falsified if** the default ratio < 5 or the matched ratio >= 2.
- *H5 (CPU jobs, ~20 ms pure Python, 2-CPU worker):* with defaults, Taskiq and arq (one process) reach <= 60% of Celery's jobs/s (prefork, one process per CPU). **Falsified if** either reaches > 80% (60-80% = inconclusive).

## Measurement design

- **Stack (Docker Compose, CPU and memory capped):**
  - `redis` (broker, redis:8.2, 1 CPU, stock config, no AOF; broker durability is not under test) and `ledger` (a second redis, 0.5 CPU) where every job execution records `HINCRBY runs <job_id> 1` and a timestamp. Lost = enqueued but 0 runs; duplicate = > 1 run.
  - `api` (1 CPU, 1 GB): FastAPI 0.168.x on uvicorn, 1 worker. One `POST /enqueue/<lib>` per library using that library's documented client (Celery `.delay()`, Dramatiq `.send()`, Taskiq `await .kiq()`, arq `await pool.enqueue_job()`, RQ `queue.enqueue()`), plus `POST /bg/<job>` using `BackgroundTasks`.
  - `worker` (2 CPU, 1 GB): one library at a time, started with its documented CLI.
  - `loadgen`: k6 (pinned image) constant-arrival-rate for the API tests; a small Python enqueuer for the throughput and crash tests.
- **Jobs:** `io` = wait 50 ms (`await asyncio.sleep` in async libraries, `time.sleep` in sync ones, as their docs show); `cpu` = pure-Python loop calibrated to ~20 ms on one core; `long` = wait 1 s (crash test).
- **Configs per library:**
  - `default`: the documented CLI with no tuning flags.
  - `matched` (speed tests only): 100 in-flight jobs per worker for `io` (Celery threads pool `-c 100`, Dramatiq `--processes 2 --threads 50`, Taskiq `--max-async-tasks 100`, arq `max_jobs=100`, RQ: no in-process concurrency, so 2 workers and reported as such); one process per CPU for `cpu`.
  - `safe` (crash test only): each library's documented at-least-once setting. Celery `task_acks_late` + `task_reject_on_worker_lost`; Taskiq `RedisStreamBroker` (acks); Dramatiq, arq, RQ: their documented recovery settings, confirmed from docs in Session 2 and written here before the run.
- **Throughput:** enqueue N jobs with the worker stopped (io: 10,000; cpu: 2,000), start the worker, jobs/s = N / (last completion - first completion). Also record the enqueue time.
- **Crash:** enqueue 2,000 `long` jobs, start the worker, `docker kill -s KILL` the worker at t = 10 s, restart it 2 s later, observe 120 s after restart. Report: in flight at kill, completed, lost, duplicated, time until the last killed job came back. One extra Celery `safe` cell with `visibility_timeout=60` to show the setting is what controls recovery (labelled as an extra, not scored).
- **API:** k6 at 100 and 500 req/s for 30 s (after a 10 s warm-up) on each `/enqueue/<lib>`, worker stopped; p50/p99/max latency and error count. `BackgroundTasks` with `io` and `cpu` jobs at 50 req/s, plus `GET /health` latency measured at the same time to show the effect on other requests.
- **Cells:** throughput 5 libs x 2 jobs x 2 configs = 20; crash 5 x 2 configs + 1 extra = 11; API 5 libs x 2 rates + 2 BackgroundTasks = 12. **Repeats:** 3 rounds, order shuffled per round; first cell of each server start discarded as warm-up. Median and range reported.
- **Stop rules:** stop and report on any harness error; on loadgen or ledger CPU > 80% (they must not be the bottleneck); swap growth > 1 GB in a cell; Mac on battery; a ledger count that does not add up (completed + lost != enqueued).
- **Record in every row:** library + version, config, job type, N, round, order, timestamp, Docker limits, swap before/after.
- **Reproducibility:** `run.py` resumable; `analyze.py` builds every table from `results/runs.jsonl`; raw ledger dumps saved per crash cell.

### Time estimate (estimate, not measured)

Probe ~30 min. Full run: throughput ~60 cells x ~1 min, crash ~33 x ~3 min, API ~36 x ~1 min: about 3-3.5 h, local only, no API spend.

### Amendment A1 (2026-12-19, after reading the docs, before any data; hypotheses unchanged)

- **Taskiq `default` = `RedisStreamBroker`**, the broker in the taskiq-redis README quick start ("Or ListQueueBroker if you don't want acknowledges"). The plan's draft assumed the list broker was the default; it is not. `ListQueueBroker` runs as a labelled extra crash cell, not scored in H1. This makes H1 harder to hold, not easier.
- **`safe` configs, fixed now from the docs:** Celery `task_acks_late=True` + `task_reject_on_worker_lost=True` (Redis `visibility_timeout` left at its documented 1 h default); RQ `Retry(max=3)` on enqueue (RQ docs: `Retry(max, interval)`); Dramatiq, arq and Taskiq: no separate safe setting (Dramatiq acks after processing, arq documents "pessimistic execution", Taskiq streams ack `when_saved` by default), so their `default` cell is also their `safe` cell. Crash cells: Celery x2, RQ x2, Dramatiq, arq, Taskiq, plus extras Celery `visibility_timeout=60` and Taskiq `ListQueueBroker` = 9 per round.
- **Crash test details:** `long` job = 2 s wait; 100 jobs enqueued before the worker starts; `docker kill -s KILL` the whole worker container 3 s after it starts; `docker start` it 2 s later; observe 120 s after restart. Every job records `starts` and `runs` in the ledger. In flight at kill = started and not finished at the kill. **Lost = in flight at kill and not finished by the end of the window** (the H1/H2 metric). Also reported: jobs never started and not finished by the window end, and jobs run to completion twice.
- **Concurrency defaults inside Docker:** libraries that size themselves by CPU count see the Docker VM's 8 CPUs, not the 2-CPU quota. That is what their defaults do in a container; the process and thread count each library actually started is recorded per cell.

### Amendment A2 (2026-12-19, after the probes, before the full run; hypotheses unchanged)

- **Crash kill timing:** kill 1 s after the first job starts (ledger `starts` >= 1), not 3 s after worker start. Reason: in the probe, Taskiq finished all 100 jobs before the 3 s kill, so the test measured nothing for it. With the change every library had jobs in flight (probe2: Celery 8, Dramatiq 52, Taskiq 100, arq 10, RQ 1).
- **Crash extended observation:** round 1 only, each crash cell keeps watching to 660 s after restart (covers Dramatiq's 60 s heartbeat, arq's 300 s job timeout, RQ's 600 s maintenance interval and Taskiq's 600 s `idle_timeout`; not Celery's 1 h visibility timeout, which the `safe_vt60` extra covers). Reported as "back late" vs "never back". **H1/H2 are still scored only on the 120 s window, exactly as locked.**
- **Throughput metric:** primary = jobs/s over the first 99% of completions (`0.99 N / (t_99% - t_first)`); the plain `N / (t_last - t_first)` and the tail after the 99th percentile are reported next to it. Reason: in diagnostics Dramatiq finished 99% of 1,000 io jobs in 0.82 s but one straggler finished at 30.1 s (its consumer was in fetch backoff); one stuck job should not define jobs/s, but the tail is a real finding and is reported. H4/H5 are scored on the primary metric.
- **N:** io 2,000 and cpu 600 jobs per cell (was 10,000 / 2,000). Reason: at defaults RQ drains ~16 io jobs/s and arq ~20/s (arq polls every 0.5 s, `poll_delay=0.5`, max 10 jobs), so 10,000 jobs would take 8-10 min per cell.
- **API baseline cell added:** `/health` alone at 20 req/s, to compare with `/health` while `BackgroundTasks` runs io/cpu jobs at 50 req/s.
- **Cells:** 20 throughput + 9 crash + 13 API = 42 per round, 126 total, order shuffled per round (seeded).
- **Approved by the user 2026-12-19 ("go").** Time estimate (revised, estimate): round 1 ~2.1 h (extended crash observation), rounds 2-3 ~50 min each: ~3.8 h total.

## Handoff log

(One entry per session: date, what was done, numbers, what the next session needs.)

- 2026-12-19 Session 1 start: keyword brief written (yellow leaning green: 1 direct competitor, throughput-only, no crash test). Versions: celery 5.7.0, dramatiq 2.2.1, taskiq 0.13.0 + taskiq-redis 1.2.4, arq 0.28.0, rq 3.1.0, fastapi 0.168.3, uvicorn 0.58.0, redis-py 8.2.1. Machine: 24 GB RAM, 8 cores, 83 GB disk free; Docker not running. Next: user locks H1-H5, then probe.
- 2026-12-19: user locked H1-H5 ("lock"). No data existed at lock time.
- 2026-12-19 harness built in `experiments/python-task-queues-fastapi/` (Dockerfile, two lock files, compose, app/*, k6/load.js, run.py). Findings while building (not measurements): arq 0.28.0 requires redis-py < 6 while taskiq-redis 1.2.4 needs >= 8, so arq runs in its own image (`hnq-arq`, redis-py 5.3.1 + hiredis); Celery needs the `celery[redis]` extra (kombu imports `packaging`); taskiq-redis `RedisStreamBroker` reclaims unacked messages only after `idle_timeout=600000` ms (10 min) and its autoclaim lock has no timeout by default (source comment: "can remain locked indefinitely"). Selftest PASS. Default worker sizes seen inside the 2-CPU container: Celery 9 processes (8 children), Dramatiq 9 processes / 98 threads, Taskiq 3 processes, arq 1, RQ 1 (+1 fork per job). CPU job calibrated: CPU_ITERS=600000 -> 19.7 ms median (19.1-21.2). Redis server 8.2.13, k6 v2.4.0. Probe blocked: Mac on battery (stop rule). Next: `python3 run.py probe` on AC (~25 min estimate).
- 2026-12-19 Session 1 probe (`run.py probe`, results/probe.jsonl, 2 repeats, AC power, swap flat at 5,328 MB):
  - Crash, kill at 3 s after worker start: Celery default 8/8 in-flight lost both runs (+32 reserved jobs not done by window end); Celery safe 0/8 back within 120 s both runs (+24 not done). **Taskiq: 0 in flight at the kill both runs (all 100 jobs had finished in < 3 s), so the fixed-time kill did not test it.** Design flaw -> A2 (kill 1 s after the first job starts).
  - Throughput io, 10,000 jobs, default: Celery 154.6 / 152.8 jobs/s (9 processes); Taskiq 3,058 / 3,021 jobs/s (3 processes). Repeats within 1.2%.
  - API enqueue at 500 req/s (worker stopped): Celery p50 0.59/0.55 ms, p99 1.00/0.97 ms; Taskiq p50 0.48/0.49 ms, p99 0.85/0.99 ms; 0 failed, 0 dropped.
  - Gate: (a) stable PASS; (b) effect > noise PASS for throughput and Celery crash, API differences are sub-0.2 ms (this is H3's answer, not a gate failure); (c) machine PASS. Crash harness needs A2 before the full run; `run.py probe2` checks it.
- 2026-12-19 probe2 (`run.py probe2`, results/probe2.jsonl, event-triggered kill): in flight at kill Celery 8, Dramatiq 52, Taskiq 100, arq 10, RQ 1; 0 of them back within 120 s for any library. Dramatiq completed 0 jobs in the 120 s after restart (its 48 unstarted jobs were prefetched into dead consumers; requeue needs heartbeat timeout 60 s + maintenance, which runs on 0.1% of commands). Throughput (1,000 io / 400 cpu jobs, default): RQ 15.9 / 36.3 jobs/s, arq 20.1 / 44.6, Dramatiq 41.5 / 62.3. Diagnostics (not data): arq io rate = 10 jobs per 0.5 s poll; Dramatiq io drain 0.78-1.59 s for 1,000-2,000 jobs in 2 of 3 repeats, but one repeat had a single job finish at 30.1 s (consumer backoff) -> A2 throughput metric. Next: user approves A2 + ~3.8 h, then `python3 run.py matrix`.
- 2026-12-19 Session 3 full run (`run.py matrix`, results/runs.jsonl, 126/126 rows, 13:29-16:13, AC power, swap flat 5,304 MB, exit 0). `analyze.py` -> results/analysis.json + tables.md. Verdicts as locked:
  - H1 HELD: all 5 libraries lost 100% (median) of in-flight jobs within 120 s. Extended (round 1, 660 s): Dramatiq all 52 back by 144 s, arq all 10 by 309 s, RQ safe 1 by 608 s; Celery default/safe, RQ default, Taskiq stream and list got 0 back.
  - H2 HELD: Celery acks_late + reject_on_worker_lost got 0/8 back in 120 s (and 0 in 660 s); visibility_timeout=60 got 8/8 back (last 94 s).
  - H3 FALSIFIED: Celery/Taskiq enqueue p99 at 500 req/s = 0.95 (0.859 vs 0.908 ms).
  - H4 HELD: default Taskiq/Celery io = 19.37x (2,991 vs 154 jobs/s); matched 0.85x (Taskiq 1,660 vs Celery threads 1,947).
  - H5 FALSIFIED: cpu default Taskiq 1.89x Celery (95.8 vs 50.8 jobs/s), arq 0.97x. Celery default runs 8 children on 2 CPUs; at -c 2 it gets 92.0.
  - BackgroundTasks: cpu jobs push /health p99 to 1,526 ms (vs 3.4 ms none); io jobs 3.8 ms.
  - Diagnostic after run (not data): after Taskiq stream worker kill + restart, XPENDING shows all 100 still pending in the group, held by the dead consumer; new jobs run fine. So Taskiq jobs are stuck in Redis, not deleted.
  Next: Session 4 (article draft, figures, cover, checks).
- 2026-12-19 follow-up (`followup_taskiq.py`, not pre-registered, 1 run): Taskiq stream broker, kill -9 then restart, watched 1,801 s: 0 of 100 back, XPENDING 100 throughout (held by the dead consumer), restarted worker healthy. Session 4: draft docs/drafts/python-task-queues-fastapi.md, 4 figures + cover, check_article 55/55, guard PASS, overlap 0, dry run OK. Pushed experiment to hardnumbers-experiments (user approved 2026-12-19).
