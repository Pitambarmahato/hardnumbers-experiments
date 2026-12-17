## Question

An LLM app streams tokens from a model API to a browser. The web framework in the middle holds one long-lived connection per user and relays every token. Questions:
1. How many concurrent token streams does one FastAPI process hold vs one Fastify process before users notice (first token late, tokens dropped)?
2. Below that limit, does the framework change time to first token at all?
3. When a user closes the tab mid-answer, does the default code stop the upstream LLM call, or keep paying for tokens nobody reads?
4. SSE or WebSocket: does the transport change capacity?

**Pre-registered hypotheses (LOCKED 2026-12-16 by the user, before any real data; never edit after the run):**
- *Expected (the boring answer every post gives):* Node/Fastify is faster; streaming is I/O-bound so both frameworks are fine for LLM apps.
- *H1:* one Fastify process holds >= 2x the SSE stream capacity of one FastAPI process. **Falsified if** the Fastify/FastAPI SSE capacity ratio < 2.0.
- *H2:* at every load step below FastAPI's SSE capacity, the median time-to-first-token (TTFT) differs by < 5 ms between the two. **Falsified if** the median TTFT gap > 10 ms at any such step (5-10 ms = inconclusive).
- *H3:* with each framework's documented default streaming code, on client disconnect FastAPI stops the upstream LLM stream within 1 s, Fastify keeps pulling upstream tokens. **Falsified if** FastAPI's upstream keeps sending > 1 s after the disconnect, or Fastify's stops within 1 s (either reversal falsifies).
- *H4:* memory per open stream (RSS slope) for FastAPI >= 2x Fastify. **Falsified if** the ratio < 2.0.
- *H5:* within each framework, WebSocket capacity is within +/-20% of SSE capacity. **Falsified if** |WS/SSE - 1| > 0.20 for either framework.

## Measurement design

- **Stack (each in Docker, `--cpus` and memory capped):**
  - `fake-llm` (Go, 2 CPU): OpenAI-compatible `POST /v1/chat/completions` with `stream: true`; sends 300 token chunks, one every 20 ms (about 6 s per answer), then `[DONE]`. Counts chunks written per request and records the time of the last chunk written after a client hang-up. `GET /stats`, `POST /reset`.
  - `fastapi` (1 CPU, 1 GB): FastAPI 0.168.x on uvicorn (uvloop + httptools), 1 worker. SSE via `fastapi.sse.EventSourceResponse`; WebSocket via `@app.websocket`. Upstream via one shared `httpx.AsyncClient` streaming. Code follows the FastAPI docs' pattern, no extra disconnect handling (default behaviour is what H3 tests).
  - `fastify` (1 CPU, 1 GB): Fastify 5.12.x, `@fastify/sse`, `@fastify/websocket`; upstream via Node's built-in `fetch` streaming. Code follows the plugins' README pattern, no extra disconnect handling.
  - `loadgen` (Go, 2 CPU): opens N streams, records per stream the request time, first-token time, every token arrival time, token count, errors.
- **Load steps:** N = 100, 500, 1,000, 2,000, 4,000, 8,000 concurrent streams. Each step: open N streams ramped over 5 s, each client re-requests as soon as its answer ends (closed loop), hold 30 s, measure only answers that start after the 5 s ramp. Stop the ladder after the first failed step + one more.
- **Metrics per step:** TTFT p50/p99 (request sent -> first token chunk received); inter-token gap p99 (minus the 20 ms upstream interval = added delay); tokens delivered / tokens expected; errors (connect, reset, timeout); server CPU % and RSS from `docker stats` every 2 s.
- **Capacity (H1, H5):** the highest N where TTFT p99 <= 500 ms AND delivered >= 99% AND errors = 0. Reported as a step value (coarse by design; say so).
- **TTFT gap (H2):** framework median TTFT minus the other's, at each step both passed.
- **Memory per stream (H4):** least-squares slope of median RSS vs N over the steps both passed (MB per 1,000 streams).
- **Disconnect test (H3):** 200 SSE streams (and 200 WS); each client closes its socket 2 s after its first token. From `fake-llm`: chunks written after the client hang-up time and seconds until the upstream stream ended. Expected with no leak: ~0 extra chunks and < 1 s. A leak shows as ~200 extra chunks (the full rest of the answer).
- **Cells:** 2 frameworks x 2 transports x 6 load steps + disconnect test x 2 x 2. Baseline for "added delay" = loadgen connected straight to `fake-llm` (no framework) at each step, same session.
- **Repeats:** 3 rounds; framework/transport order rotated per round. Discard a 10 s warm-up per server start. Repeats show repeatability; report the median and range.
- **Stop rules:** stop and report on any harness error, loadgen or fake-llm CPU > 80% (they must not be the bottleneck), swap growth > 1 GB during a step, or Mac on battery.
- **Record in every row:** framework + version, transport, N, round, order, timestamp, Docker limits, swap used before/after.
- **Reproducibility:** `run.py` resumable; `analyze.py` builds every table from `results/runs.jsonl`; raw per-stream timings saved per run.

### Amendment A1 (2026-12-16, after the probe, before the full run; hypotheses unchanged)

- **Load steps changed** from 100/500/1k/2k/4k/8k to **100, 200, 300, 400, 500, 600, 800, 1,000, 1,500, 2,000**. Reason: in the probe both FastAPI and Fastify SSE passed at 100 and failed at 1,000, so the planned grid would report the same capacity (100) for both and could not score H1/H5. Ladder still stops after the first failed step + one more.
- **Loadgen fixes (harness, not the measured systems):** (1) the SSE client sends `Accept: text/event-stream` like a browser EventSource (without it `@fastify/sse` treats the request as non-SSE and returns 500); (2) a request cut by the drain deadline before headers counts as incomplete, not an error (same rule as cuts after headers); (3) error strings grouped by kind.
- **Fastify SSE wire format:** handler yields plain strings so `@fastify/sse` sends `data: tok` raw, the same bytes FastAPI's `ServerSentEvent(raw_data=...)` sends (the object form JSON-encodes the string, adding quotes).
- uvicorn `--ws` left at its default (`auto`) after `--ws websockets` printed a deprecation warning.

### Amendment A2 (2026-12-16, after the stability repeat, before the full run; user approved; hypotheses unchanged)

- Steps 50 and 150 added: **50, 100, 150, 200, 300, 400, 500, 600, 800, 1,000, 1,500, 2,000**. Reason: FastAPI SSE sits at its edge at 100 (passed 2 of 3 probe runs).
- User chose to run the full matrix without restarting the Mac (swap 29.1/29.7 GB). Swap is recorded per cell; the >1 GB swap-growth stop rule stays; any cell run with swap growth is reported.

## Handoff log

(One entry per session: date, what was done, numbers, what the next session needs.)

- 2026-12-16 Session 1 start: plan + hypotheses locked. Versions found: fastapi 0.168.1, uvicorn 0.57.0, fastify 5.12.10, @fastify/sse 0.6.4, @fastify/websocket 11.3.8, Node 25.2.0 host. Machine: 24 GB RAM, 8 cores, swap 28.9/29.7 GB used, Docker stopped, on AC.

- 2026-12-16 Session 1 probe (`run.py probe`, results/probe.jsonl + probe2.jsonl, 1 process, 1 CPU each, SSE):
  - Capacity: both failed at 1,000 (FastAPI TTFT p99 3,427 ms, 94.7% delivered; Fastify p99 621 ms, 100% delivered). Repeats at 100/300: Fastify passed 300 twice (p99 90/123 ms, CPU 64-66%); FastAPI failed 300 twice (p50 253/279 ms, CPU 100%). FastAPI at 100 is at its edge: CPU 62-84%, TTFT p99 136 / 216 / 902 ms across 3 runs (passes twice, fails once).
  - Disconnect (200 streams, hang-up 2 s after first token): FastAPI SSE upstream stopped in 1 ms median, but 1/200 ran to the end (+200 chunks) and 5 ran ~0.3 s on; FastAPI WS stopped in 22 ms (max 8 extra chunks); Fastify SSE stopped in 20 ms (max 2 extra); **Fastify WS never stopped: 200/200 upstream answers ran to completion (+200 chunks each, +4.06 s)**.
  - Harness: loadgen CPU <= 29%, fake-llm <= 77% median (limit 160%); no harness stop rule hit.
  - Machine: swap 28.9-29.1 GB of 29.7 GB used throughout; +107 MB swap growth during the one FastAPI-100 outlier (902 ms).
  - **Gate:** (b) effect >> noise: PASS (300 streams separates them in every run). (a) stability: PASS for Fastify, MARGINAL for FastAPI at 100 (its capacity edge). (c) machine: MARGINAL (swap nearly full). Proposed A2: add steps 50 and 150; restart the Mac before the full run to clear swap.
- 2026-12-16 full run attempt 1: stopped after its first cell. The no-framework baseline failed at 50 streams (TTFT p99 604 ms, gap p99 490 ms) with swap 28.8/29.7 GB. Moved to results/excluded/ with REASONS.md. New stop rule: any failed no-framework baseline cell stops the run.
- 2026-12-17: idle background processes stopped (user approved). Swap 6.5 GB used, 61% memory free. Full run restarted.
- 2026-12-17: attempt 2 stopped at `load|direct|upstream|150|r1` (baseline stop rule). Causes found: (1) old experiment containers auto-restarted with Docker (Langfuse `hnlf-*`, OpenLIT + ClickHouse, NATS; ~4.5 GB in the 8 GB Docker VM, hnlf-clickhouse at 80% CPU) - stopped and set to `--restart=no`, nothing deleted; (2) a desktop editor started on the host during the step (+4.7 GB, ~60% CPU). Cell moved to excluded/. 50 and 100 baseline cells kept (taken before both).
- 2026-12-17: one more background service stopped (user approved); an editor and a chat app stayed open by user choice. Run resumed.
- 2026-12-17 Session 3 DONE: `run.py matrix`, 3 rounds, 146 load cells + 12 disconnect cells, no failed baseline, no harness saturation. Swap growth > 300 MB in 3 cells (fastapi ws 200 r1 +336 pass; fastapi ws 100 r2 +695 FAIL; fastify sse 600 r3 +436 pass). `analyze.py` -> results/analysis.json, tables.md.
  - Capacity (highest passing step, R1/R2/R3, median): FastAPI SSE 600/400/300 -> 400; Fastify SSE 1000/1000/800 -> 1000; FastAPI WS 300/300/300 -> 300; Fastify WS 800/800/600 -> 800. FastAPI SSE is non-monotonic near its edge (TTFT p99 191-622 ms between 200 and 600).
  - **H1 held** (2.5x by the locked rule; per-round 1.67/2.5/2.67; 3.0x by first failing step). **H2 falsified** (gaps 1.3/0.8/2.1 ms at 50/100/150, but 10.8 ms at 200 and 173.6 ms at 300, all below FastAPI's capacity 400). **H3 falsified** (FastAPI stops in 1-22 ms median, 4/600 SSE streams ran to the end; Fastify SSE stops in 20 ms; Fastify WS 600/600 ran to the end, +3.98 s, 119,757 extra chunks). **H4 falsified** (116 vs 88 MB per 1,000 streams, 1.32x). **H5 falsified** (WS/SSE FastAPI 0.75, Fastify 0.80).
  - Light load (100 streams): FastAPI SSE CPU 48% vs Fastify 27%; added TTFT p50 over no-framework: FastAPI 1.9 ms, Fastify 0.9 ms.
  - Next: Session 4 (article draft, figures, checks).
- 2026-12-17 Session 4: follow-up check (not pre-registered) `run.py followup`: Fastify `/ws-abort` (AbortController on close), 3 x 200 streams: upstream stopped 0.5 ms median (max 3.7 ms), 0/600 ran to the end. Draft `docs/drafts/fastapi-sse-websocket-fastify-llm-streaming.md` (title score 87/87), 3 figures + cover, check_article 36/36, rewrite_guard PASS, overlap check 0 shared runs (7 sources read), create_article_draft dry-run OK. Not pushed; not uploaded.
