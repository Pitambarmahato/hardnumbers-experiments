# Pre-registration: FastAPI under four ASGI servers

Copied from the project plan. Hypotheses H1-H5 were locked on 2026-12-19, before any data, and never edited. Amendments A1-A5 were written before the data they affect.

## Question

One FastAPI app served four ways, same container limits: **Uvicorn** (`--workers 2`), **Gunicorn + uvicorn-worker** (`-w 2`), **Granian** (`--interface asgi --workers 2`), **Hypercorn** (`-w 2`). Questions:
1. **Capacity:** highest request rate each server holds with p99 <= 100 ms and 0 errors, on a tiny JSON endpoint and on an endpoint that awaits 50 ms of I/O (stands in for a database call).
2. **Deploy, one server:** `docker stop` (SIGTERM, then SIGKILL after Docker's default 10 s) while 50 requests of 5 s each are in flight and new requests keep arriving: how many in-flight requests finish, how many new ones fail, and how they fail (refused, reset, 5xx).
3. **Rolling restart behind a proxy:** two replicas behind nginx (stock config), restart one then the other under steady load: failed requests per server.
4. **Memory:** container RSS idle and under fixed load.

Shutdown defaults read from the source before any data (2026-12-19): Uvicorn `timeout_graceful_shutdown=None` (no limit), Gunicorn `graceful_timeout=30`, Hypercorn `graceful_timeout=3 s`, Granian `--workers-kill-timeout` disabled.

**Pre-registered hypotheses (LOCKED 2026-12-19 by the user, before any real data; never edit after the run):**
- *Expected (the boring answer every post gives):* Granian is fastest everywhere, Hypercorn slowest, and Gunicorn in front of Uvicorn is the safe choice for deploys.
- *H1 (JSON capacity):* Granian's capacity on the JSON endpoint is >= 1.5x Uvicorn's. **Falsified if** < 1.2x (1.2-1.5 = inconclusive).
- *H2 (I/O capacity):* on the 50 ms I/O endpoint, Uvicorn, Gunicorn+Uvicorn and Granian are within 20% of each other (the server stops mattering once the handler waits). **Falsified if** the spread between best and worst of the three is > 35%.
- *H3 (SIGTERM with 5 s requests in flight):* Hypercorn finishes < 10% of the in-flight requests (its 3 s graceful timeout); Uvicorn, Gunicorn and Granian each finish >= 90%. **Falsified if** Hypercorn finishes >= 50%, or any of the other three finishes < 50%.
- *H4 (rolling restart behind stock nginx):* every server ends with <= 0.1% failed requests, so the server choice does not decide deploy errors here. **Falsified if** any server has > 1% failed (0.1-1% = inconclusive).
- *H5 (memory):* Granian's idle container memory is <= 60% of Uvicorn's (both 2 workers). **Falsified if** > 85%.

## Measurement design

- **Stack (Docker Compose):** `app` (FastAPI 0.168.3 on one of the four servers, 2 CPU, 1 GB, Python 3.13-slim, wheels only), `k6` (2 CPU, pinned), `nginx` (stock `proxy_pass` to two replicas, test 3 only). One server at a time.
- **Endpoints:** `/json` (small dict), `/io` (`await asyncio.sleep(0.05)`), `/slow?s=5`, `/health`.
- **Metrics:** capacity = highest passing step of a constant-arrival ladder (30 s per step after 10 s warm-up; pass = p99 <= 100 ms, 0 failed, < 1% dropped iterations). Deploy: per request outcome (2xx, 5xx, refused, reset, timeout) from k6 with timestamps relative to the signal; in-flight finished %; time from SIGTERM to container exit. Rolling: failed requests / total during the restart window. Memory: `docker stats` RSS idle (30 s after start) and at a fixed 500 req/s on `/io`.
- **Cells:** capacity 4 servers x 2 endpoints; SIGTERM 4; rolling 4; memory 4. **Repeats:** 3 rounds, order shuffled per round, first cell of each server start discarded as warm-up.
- **Stop rules:** stop and report on any error, any outlier that reappears mid-run, or any quota/limit warning. Never retry blindly.
- **Record in every row:** tool versions, model, date, config, mode, round, order. Save the raw output of every run.
- **Reproducibility:** `run.py` is resumable, `analyze.py` regenerates every table from `results.jsonl`, and both run from a fresh clone.

### Amendment A1 (2026-12-19, after harness checks, before the probe and full run; hypotheses unchanged)

- **SIGTERM timing:** the app writes a marker file when each `/slow` request starts; the runner sends `docker stop` as soon as all 50 have started (about 4.8 s of each 5 s request left), and reads the signal time from the container clock (`docker exec ... time.time()`, about 0.1 s uncertainty) so it lines up with k6's timestamps. Reason: in two harness checks (not data) the fixed "4 s after k6 launch" signal landed when only about 1 s (then 3.8 s) of the requests remained, because k6 takes about 3 s to start; that could not separate Hypercorn's 3 s grace from shutdown overhead.
- **Deploy outcomes split in three:** in flight at the signal, sent during the drain (signal to exit), sent after exit. k6 error codes are kept raw (`err_<code>`) and mapped in `analyze.py`.
- **Harness-check observations (not data, not scored):** Hypercorn finished all 50 in-flight 5 s requests and exited after 4.94 s, despite `graceful_timeout=3 s`; new requests sent during the drain mostly failed with connection reset or a 30 s request timeout for both Hypercorn and Uvicorn.

### Amendment A2 (2026-12-19, after the probe, before the full run; hypotheses unchanged; approved by the user 2026-12-19, "go")

- **Capacity ladder:** every server passed the probe's top step (8,000 req/s on `/json`, p99 0.6-1.0 ms), so the ladder now runs 4,000 to 32,000 in steps of 4,000. A follow-up check (not data) found the ceiling between 16,000 and 24,000 req/s, with k6 near its 2-CPU limit, so **k6 gets 4 CPUs**. Per step the runner logs the max CPU of the app and k6 containers; a failing step where k6 is above 80% of its quota is flagged `loadgen_limited` and reported, not counted as the server's limit.
- **Rolling restart:** wait 15 s (was 5 s) after a restarted replica is healthy before stopping the next one. Reason: in the probe both Uvicorn and Hypercorn showed about 6-7% HTTP 502, all in one 4-5 s window right after the second replica stopped. Nginx's documented passive check (`max_fails=1`, `fail_timeout=10s`) still had the first replica marked down, so both upstreams looked dead. That measures the restart spacing, not the server. The 5 s result is kept as a probe observation.
- **Estimate (not measured):** about 55 min per round, about 2.8 h for 3 rounds.

### Amendment A3 (2026-12-19, during the full run, after round 1; hypotheses unchanged; approved by the user 2026-12-19, "go")

- **What went wrong:** k6 pre-allocated only 200 VUs. On `/io` (about 50-65 ms per request) 4,000 req/s needs about 260, so k6 added VUs mid-step and dropped > 1% of iterations, failing steps while the app and k6 CPUs were low (Granian `/io` 4,000: app 63%, k6 48%, 1.03% dropped; Uvicorn `/json` 8,000: p99 24 ms, 1.33% dropped). The capacity numbers measured k6, not the servers. Run stopped after 21 rows.
- **Fix:** `preAllocatedVUs = ceil(rate x 0.1) + 200`, `maxVUs` = twice that. Checked (not data): Uvicorn `/json` 8,000 and 12,000 now pass with 0% dropped; Granian `/io` still fails at 4,000 (p99 106 ms) and collapses at 8,000 (p99 30 s, 98% dropped), so that is the server, not k6.
- **Finer steps:** `/json` 4,000, 8,000, then every 2,000 to 32,000; `/io` every 2,000 from 2,000 to 16,000 (round-1 `/io` limits all sat between 4,000 and 12,000, too coarse for H2's 20%/35% thresholds).
- **Data handling:** the 9 capacity rows run before the fix moved to `results/excluded/` with reasons; the 12 deploy, rolling and memory rows from round 1 are unaffected and kept. Capacity is re-run for all 3 rounds.
- **Disclosure:** this change was made after seeing round-1 capacity numbers. It fixes the load generator, not the pass rule, and is reported in the article.
- **Estimate (not measured):** about 2.5-3 h remaining.

### Amendment A4 (2026-12-26, before any further data; hypotheses unchanged; user chose to proceed on the recommended faster option, "let's proceed on the incomplete experiment")

- **What went wrong with A3:** pre-allocating ceil(rate x 0.1) + 200 VUs made connection count grow with the rate (about 1,200 connections at 10,000 req/s). Capacity then measured rate plus connection count. After A3, `/json` capacity fell (Granian 20,000 -> 8,000, Gunicorn 16,000 -> 12,000, Hypercorn 12,000 -> 10,000), and Granian collapsed at 10,000 (p99 about 60 s, 17% failed). Probable cause (not confirmed): Granian's default backpressure of 1,024 requests in progress (512 per worker, `server/common.py`).
- **Fix:** every capacity step uses a fixed pool of 1,000 VUs (= 1,000 connections), `preAllocatedVUs = maxVUs = 1000`, for every server and every rate. Pass rule unchanged.
- **Scope cut for time:** capacity runs **one round** (r1), not three. Deploy, rolling and memory run rounds 2 and 3 as planned (round 1 kept). H1 and H2 are scored from one round and the article says so. The separate Granian 1,000 vs 2,000 connection check is dropped; Granian's high-connection behaviour is reported only as the observation above, not as a measured finding.
- **Data handling:** the 4 capacity rows run under A3 moved to `results/excluded/capacity_A3_variable_connections.jsonl` with reasons.
- **Disclosure:** made after seeing round-1 capacity numbers; it fixes the load generator, not the pass rule. Reported in the article.
- **Estimate (not measured):** about 1 h 20 min (`python3 run.py a4`).

### Amendment A5 (2026-12-26, after the A4 run and the draft, before any further data; hypotheses unchanged; user asked to strengthen the speed section, "Let's optimize this then")

- **Capacity rounds 2 and 3 restored**, exactly as in A4 (fixed 1,000 connections, same ladder and pass rule). This brings capacity back to the pre-registered 3 rounds; H1 and H2 are re-scored on the median of 3 and the article reports the new verdicts whatever they are. Round 1 is kept.
- **Follow-up, not pre-registered, not scored:** why Granian failed the `/io` ladder. Three single-round `/io` ladders on Granian only: (a) defaults with 250 connections instead of 1,000 (enough for 5,000 req/s at 50 ms); (b) `--backpressure 4096` with 1,000 connections; (c) `--loop asyncio` with 1,000 connections. Reported as diagnostics in their own section, labelled 1 run each.
- **Estimate (not measured):** about 1 h 10 min (`python3 run.py a5`).


## Handoff log

(One entry per session: date, what was done, numbers, what the next session needs.)

- 2026-12-19: user locked H1-H5 ("lock"). No data existed at lock time.
- 2026-12-19 harness built in experiments/fastapi-asgi-servers (Dockerfile, compose with app/app1/app2/nginx/k6, app/main.py, k6/ladder.js + deploy.js, run.py). Selftest PASS: processes uvicorn 4 / gunicorn 3 / granian 3 / hypercorn 4. Versions: fastapi 0.168.3, starlette 1.11.1, uvicorn 0.58.0 (uvloop 0.24.0, httptools 0.9.0), gunicorn 27.0.1 + uvicorn-worker 0.4.0, granian 2.8.10, hypercorn 0.18.0, Python 3.13.18, k6 v2.4.0, nginx 1.29.8. Amendment A1 written. Probe started.
- 2026-12-19 probe (`run.py probe`, results/probe.jsonl, 1 pass, AC power, swap flat 3,864 MB):
  - Capacity `/json`, steps 2,000/4,000/8,000: all four passed every step (p99 at 8,000: Uvicorn 0.6, Gunicorn 0.6, Granian 0.8, Hypercorn 1.0 ms). Ceiling not reached -> A2. Follow-up check (not data): Uvicorn 16,000 p99 8.5 ms / 24,000 p99 290 ms and 14% dropped; Granian 16,000 p99 7.4 / 24,000 p99 38.8, 4.4% dropped; k6 at up to 159% of 200%.
  - SIGTERM, 50 x 5 s in flight, about 4.8 s left: all four finished 50/50 and exited after 4.90-5.35 s. New requests during the drain mostly failed: Uvicorn 11 ok of 307 (288 connection reset), Gunicorn 11 of 535 (519 connection refused), Granian 3 of 490 (483 refused), Hypercorn 10 of 307 (171 request timeouts at 30 s, 101 reset). k6 error codes kept raw.
  - Memory idle / at 500 req/s: Uvicorn 92.2/98.5 MB, Gunicorn 79.6/86.1, Granian 104.8/116.7, Hypercorn 93.2/102.2.
  - Rolling (5 s gap): Uvicorn 6.79% failed, Hypercorn 6.01%, all HTTP 502 in one window after the second stop -> nginx fail_timeout artefact -> A2.
  - Gate: (a) deploy outcomes match the two earlier harness checks; capacity repeats only in the full run. (b) Deploy and memory differences are clear; capacity needs the extended ladder. (c) Machine PASS. Next: user approves A2 + ~2.8 h, then `python3 run.py matrix`.
- 2026-12-19 A2 approved ("go"); full run started (`run.py matrix`, results/runs.jsonl, 48 cells). analyze.py written (scores H1-H5 as locked; k6 codes mapped from grafana.com/docs/k6/latest/javascript-api/error-codes/).
- 2026-12-19 round 1 (12 kept rows): deploy in-flight finished 100% for all four; requests during drain ok: Uvicorn 27/324, Gunicorn 12/532, Granian 2/491, Hypercorn 4/303. Rolling (15 s gap): 0.0% failed for all four. Memory idle: Uvicorn 92.5, Gunicorn 82.5, Granian 104.8, Hypercorn 93.2 MB. Capacity rows invalid (k6 VU allocation) -> excluded -> A3; run stopped, awaiting approval.
- 2026-12-19 A3 approved ("go"); run resumed.
- 2026-12-26 A4 written (fixed 1,000-connection pool; capacity 1 round; deploy/rolling/memory rounds 2-3). 4 A3 capacity rows excluded. Run started: `run.py a4`, AC power.
- 2026-12-26 A4 run finished (exit 0, 44 rows: deploy/rolling/memory x 3 rounds, capacity x 1 round). Swap flat at about 12.9 GB all run (stale; was 3.9 GB on 12-19), no growth. analyze.py: H1 held (Granian/Uvicorn json 8,000/4,000 = 2.0; fragile: Uvicorn failed 8,000 at app CPU 132% of 200%, p99 197 ms, while Gunicorn+uvicorn workers reached 16,000), H2 falsified (io: Uvicorn 6,000, Gunicorn 14,000, Granian 0: p99 29.6 s, 67% dropped at 2,000 req/s with about 100 requests in flight, so not the 1,024 backpressure limit), H3 falsified (all 100% in-flight finished), H4 held (0% for all), H5 falsified (Granian 1.14x Uvicorn idle). Fixed analyze.py zero-division. Backup: experiments/runs/fastapi-asgi-servers-backup/final-a4-20261226. Next: Session 4 (article).
- 2026-12-26 Session 4: draft docs/drafts/fastapi-asgi-servers.md ("Uvicorn vs Granian vs Gunicorn vs Hypercorn: SIGTERM Tested", slug uvicorn-vs-granian-vs-gunicorn-vs-hypercorn-sigterm-tested). check_article.py 40/40; overlap_check exit 0 (no external 7-word run); seo 82/87 (no number in title); create_article_draft --dry-run OK (2,665 words). Figures: make_figures.py -> frontend/public/diagrams/asgi-{concept,mechanism,drain,capacity}.png (9-15 KB); cover docs/drafts/fastapi-asgi-servers-cover.png (2752x1536). Not yet: humanize pass, push to hardnumbers-experiments (ask), user creates draft on API + uploads images.
- 2026-12-26 humanize pass: rewrite_guard PASS (no --allow), check_article 40/40, overlap exit 0, 'you' 1->0, rhetorical ? 2->0. Experiment pushed to hardnumbers-experiments as 198884c (user approved "proceed with 1 and 2"); deploy logs gzipped (21 MB -> 1.9 MB). Next: user runs create_article_draft.py --cover, then upload_draft_images.py --apply.
- 2026-12-26 A5 written (capacity rounds 2-3 + Granian /io follow-up). Run started: `run.py a5`, AC power.
- 2026-12-26 A5 run done (exit 0): capacity now 3 rounds. H1 falsified (Granian/Uvicorn json median 0.5x; was 2.0x on r1 alone), H2 falsified. Capacity ranking unstable (Gunicorn io 14,000/6,000/2,000). Non-Granian failing steps: slowest request 0.15-1.0 s (host stalls, inferred). Granian: 6/6 failing steps had 29.6-59.2 s stalls. Follow-up (1 run each): 250 connections passed 4,000; --backpressure 4096 no stalls (p99 207 ms at 2,000); --loop asyncio still stalls -> earlier 'backpressure not the cause' claim was wrong, corrected. Article already LIVE; speed section rewritten, check_article 46/46, overlap 0, seo 82/87, 7 FAQs. New figure asgi-capacity-3r.png. User must run upload_draft_images --apply then update_live_article --apply. Experiment repo push of A5 pending approval.
