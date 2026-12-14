## Question

Self-hosted LLM observability tools, each through its own official Python instrumentation, in front of a fake
OpenAI-compatible LLM server (fixed 200 ms latency, fixed token counts; no API cost, no real model):
Langfuse (SDK 5.x, server v4), Arize Phoenix (arize-phoenix + openinference-instrumentation-openai), OpenLIT
(openlit SDK + its collector/ClickHouse), and Helicone (proxy in the request path) if it self-hosts cleanly in the probe.
Questions: (1) how much latency and app CPU does each add per LLM call; (2) how many traces does each lose when its
backend is down, slow, or when the app is killed, and does the app slow down or fail while that happens;
(3) what does each self-hosted backend cost in memory and CPU at steady load.

**Pre-registered hypothesis (lock it before any real data; edit here, never after the run):**
- *Expected (the boring answer every post gives):* "async SDK, batched in the background, near-zero overhead" (vendor docs); a few blog posts quote 12-15% or 15-60 ms without a method. Nobody reports trace loss.
- *Hypothesis (LOCKED 2026-12-13 by the user, before any code or data):*
  - H1: every SDK-based tool adds under 5 ms to p50 and under 15 ms to p99 per call at 20 calls/s.
  - H2 (the hidden failure): with the backend stopped for 60 s, the app's latency stays normal, but every SDK tool loses at least 50% of the traces from that minute, and none recovers them after the backend returns.
  - H3: `kill -9` of the app loses the traces still in the SDK's buffer: at least 1 trace per tool, and no tool writes them to disk.
  - H4: a slow backend (`docker pause` 60 s) does not raise the app's p99 by more than 50 ms for any SDK tool.
  - H5 (proxy): Helicone adds at least 10 ms to p50, and while its gateway is down the app's LLM calls fail (it is in the path).
  - H6: at steady load the Langfuse stack (web, worker, Postgres, ClickHouse, Redis, MinIO) uses at least 3x Phoenix's memory.
- *Falsified if:* (headline) any SDK tool loses under 10% of the outage-minute traces (it buffers and retries), or the app's latency rises by more than 50 ms p99 during the outage for most tools.

If the expected answer and the hypothesis are the same, this is a survey, not a Hard Numbers article. Redo the hypothesis.

## Handoff log

(One entry per session: date, what was done, numbers, what the next session needs.)

**2026-12-13, Session 1 (PASS).** Docker VM back to 8 GB (user OK). Fake OpenAI-compatible server (aiohttp, 200 ms, 50+100 tokens,
counts served calls). Phoenix `arizephoenix/phoenix:version-23.0.0`, ports bound to 127.0.0.1, `PHOENIX_ENABLE_AUTH=false`
(v23 turns auth on for non-loopback hosts, so a container rejects OTLP and REST with 401 by default; documented env override).
Client: openai 3.68.0, arize-phoenix-otel 0.17.3, openinference-instrumentation-openai 0.1.80, OTel SDK 1.46.1, 20 calls/s.
- 10 s, no outage: baseline p50 205.9 / p99 214.4 ms. Phoenix quickstart default (`register()` -> batch=False, SimpleSpanProcessor):
  p50 213.0 / p99 507.2 ms. Phoenix batch=True: p50 207.6 / p99 222.5 ms. 0 lost (201 spans = 200 calls + warm-up).
- 120 s, backend `docker stop` at 30 s, `docker start` at 90 s:
  - batch=True: app unaffected (outage-window p99 212.7 ms, 0 errors); **1,168 traces lost** of ~1,200 in the outage minute (97%); none recovered.
  - default (batch=False): **the app froze**: worst call ~1,770,839 ms (~29.5 min), run took ~30 min instead of 2, 9 call errors, 246 traces lost.
    Mechanism [Inferred]: synchronous export with retries runs on the asyncio event-loop thread, so every request waits.
Gate: harness works; effects (97% loss; minutes of blocking) >> noise (p50 within ~2 ms run to run). PASS.
Open design question for the user before Session 2: test each tool in BOTH its quickstart-default and its documented
production setup (batching), since the default alone changes the result completely.
Next (Session 2): Langfuse v4 compose (7 containers, random secrets in chmod-600 .env, ports 127.0.0.1), OpenLIT compose
(pin image tag, ports 127.0.0.1), Helicone self-host feasibility; generalise probe.py into run.py; trace counting per tool.

**Amendment A1 (2026-12-13, user decision, before any full-run data).** Each tool runs in its quickstart default AND its
documented production setup where these differ. Checked defaults: Phoenix `register()` batch=False (differs: two setups);
OpenLIT `openlit.init()` disable_batch=False (batched by default: one setup); Langfuse SDK 5 is OTel-based with batching
built in (one setup unless its docs give a different production recommendation). One venv per tool, because
openlit 1.45.0 requires openai <3.0 (gets 2.54.0) while Phoenix and Langfuse use openai 3.68.0; every tool is compared
with a baseline run in its own venv, so library differences do not count as tool overhead. Hypotheses unchanged.

**2026-12-13, Session 2 (setup done).** Images pinned: `arizephoenix/phoenix:version-23.0.0`; Langfuse `4.97.0` (compose from
langfuse v4.97.0 tag, 7 containers incl. ai-gateway; random secrets in chmod-600 langfuse/.env; all ports 127.0.0.1, web on 13000,
Postgres on 15432 because 5432 was taken); OpenLIT `ghcr.io/openlit/openlit@sha256:ccbd4883...` (v2.2.0), clickhouse 24.4.1,
nats 2.10-alpine, compose+assets from repo commit in openlit/SOURCE.txt, TELEMETRY_ENABLED=false, ports 127.0.0.1 (13001, 14317/8, 18123, 19000).
Gotchas: Phoenix 23 auth on for non-loopback hosts; Langfuse SDK 5 rejects `session_id=` on OpenAI calls (use
`propagate_attributes(session_id=...)`); Langfuse v4 events-only mode serves only `/api/public/v2/observations` (v1 traces/sessions 404);
OpenLIT stores an extra HTTP `POST` span per call (count `chat *` spans); openlit requires openai <3.
Smoke (10-15 s, 20 calls/s): every setup stored exactly calls + warm-up. Langfuse kill smoke: 3 traces lost at SIGKILL.
Idle memory: Langfuse stack ~2.16 GB, Phoenix ~0.47 GB, OpenLIT ~0.56 GB (docker stats, not yet the measured H6 value).
run.py: scenarios steady / outage / pause / kill, 120 s at 20 calls/s, receiver container stopped or paused 30-90 s, kill at 30 s
of load; stored traces counted per backend until stable 15 s. run_full.sh: 3 repeats, one backend running at a time, est. ~4 h.

**2026-12-13/14, Session 3 (full run, in progress).** Started 20:32 on battery (pmset log); the Mac slept at 21:08
("Software Sleep") during phoenix-default outage r0, which hung until 08:14 and wrote no result. The 8 runs finished before
21:08 are kept. Restarted 2026-12-14 ~08:16 on AC; run_full.sh now waits whenever pmset reports Battery Power.
r0 so far: phoenix-batch steady +1.1 ms p50 / +0.5 ms p99, pause lost 101, kill lost 15, outage lost 1,304 (app p99 226 ms);
phoenix-default steady p99 403 ms (baseline 216), pause: worst call 170,456 ms, 9 errors, 12 lost.

**Harness correction (2026-12-14 08:35, before any analysis).** The outage/pause schedule ran on the app's asyncio loop. With
phoenix-default the synchronous exporter blocks that loop, so the backend came back only when the loop got time again:
the Session 1 probe's "~29.5 min freeze" and phoenix-default pause r0's "170 s worst call" overstate the effect because the
backend stayed down far longer than 60 s. phoenix-default pause r0 moved to results/excluded/ (REASONS.md). The schedule now
runs in its own thread on wall-clock time and each run records down_at_s / up_at_s. phoenix-batch fault runs are unaffected
(their loop was never blocked). The probe numbers for phoenix-default will not be used in the article.

**Outcome (2026-12-14 10:55; experiments/llm-observability-overhead/analysis.json, tables.md).** 57 runs (3 repeats x
19 cells), 0 failed runs, every outage/pause timed 30->90 s (down 30.05-30.70 s, up 90.05-90.24 s; phoenix-batch r0
ran before the timer fix and did not log times, its loop was never blocked). Medians across 3 repeats:
- H1 REFUTED: phoenix-default adds 6.38 ms p50 (>5). Others: phoenix-batch +0.89/+0.50, langfuse +0.68/+1.95,
  openlit +2.18/+12.36 ms (p50/p99). phoenix-default p99 r0 +187 ms was one outlier (r1 +2.0, r2 +2.9).
- H2 REFUTED: the batched tools lost 90-116% of the outage minute (phoenix-batch 1,084, langfuse 1,390, openlit 1,077),
  but phoenix-default lost 2-3 and instead stalled the app (outage-window p99 36,807 ms, 8 failed calls per run);
  openlit's outage-window p99 rose 97 ms (236-334 ms).
- H3 REFUTED: phoenix-default lost 0 on kill -9 (0, 0, 1); phoenix-batch 19, langfuse 4 (2-103), openlit 29.
- H4 REFUTED: pause raised phoenix-default p99 by ~19.8 s (6 failed calls, 1 duplicate trace per run); batched tools +1-25 ms.
  Pause losses: langfuse 1,004-1,106, openlit 869-870, phoenix-batch 0-101.
- H5 not tested (Helicone not set up).
- H6 HELD: langfuse stack 2,748 MB vs phoenix 453 MB (6.07x); openlit 1,392 MB.
- Headline falsified by the registered rule (phoenix-default lost <10% in the outage). The finding is a trade-off:
  every setup either silently drops the outage minute's traces (batched) or blocks the app (Phoenix's default).
