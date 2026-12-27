# Plan and pre-registered hypotheses

## Question

Three reverse proxies, stock configs, each with 1 CPU / 256 MB, in front of the same two backends (`traefik/whoami`, 1 CPU each), one proxy at a time: **Nginx** (`proxy_pass` to an upstream of two), **Caddy** (`reverse_proxy` with two upstreams), **Traefik** (file provider, one service with two servers). Questions:
1. **Config reload under load:** 5 reloads in 60 s at a steady 2,000 req/s (keep-alive clients). Failed requests, and how they fail. Reload = `nginx -s reload`, `caddy reload` (admin API), a rewrite of Traefik's watched dynamic file.
2. **Requests in flight during a reload:** 50 requests of 5 s each (`/?wait=5s`) running when the reload happens: how many finish.
3. **Backend restart under load:** `docker stop` then `docker start` of one of the two backends at 1,000 req/s (GET), defaults only: failed requests per proxy.
4. **Throughput and memory:** highest throughput with 1 proxy CPU (closed loop, fixed client count, small response), and container memory idle and with 1,000 open keep-alive connections.

Documented defaults, read before any data (2026-12-26):
- **Nginx:** `proxy_next_upstream error timeout` (a failed connect goes to the next server; non-idempotent requests are not passed on once sent); `max_fails=1`, `fail_timeout=10s`; reload starts new workers, old workers "close listen sockets and continue to service old clients"; `worker_shutdown_timeout` unset (nginx.org).
- **Caddy:** `lb_policy random`; "Retries are disabled by default" (`lb_retries 0`, `lb_try_duration 0`); passive health checks off (`fail_duration 0`); reload is graceful, `grace_period` "eternal" by default (caddyserver.com).
- **Traefik:** retry is an opt-in middleware (off unless configured); load balancing `wrr`; file provider `watch: true`; entrypoint `graceTimeOut` 10 s (doc.traefik.io). Passive health-check defaults not confirmed verbatim.

**Amendment A1 (2026-12-27, after the probe, before the full run):** backends get **2 CPU each** (was 1). In the probe both backends ran at 105-111% of their 1 CPU in every throughput cell (Nginx proxy at 76%), so the test measured the backends. Applies to all tests. H1-H5 unchanged. Probe rows are not used in results.

**Pre-registered hypotheses (LOCKED 2026-12-26 by the user, before any data; never edit after the run):**
- *Expected (the boring answer every post gives):* all three reload with zero dropped requests; Nginx is fastest and smallest; Traefik is slowest.
- *H1 (reload, keep-alive clients):* Traefik fails 0 requests across the 5 reloads; Nginx and Caddy each fail > 0 but <= 0.1% (old workers or servers close idle keep-alive connections, and a client can send on one as it closes). **Falsified if** Nginx and Caddy both fail 0 in every round, or any proxy fails > 1%.
- *H2 (in flight during a reload):* all three finish 100% of the 50 in-flight 5 s requests. **Falsified if** any finishes < 95%.
- *H3 (backend restart, GET, defaults):* Nginx fails < 0.1% (it retries a refused connection on the other backend); Caddy and Traefik each fail >= 1% (no retries by default). **Falsified if** Nginx fails >= 1%, or Caddy or Traefik fails < 0.1%.
- *H4 (throughput, 1 proxy CPU):* Nginx's throughput is >= 1.3x Caddy's and >= 1.3x Traefik's. **Falsified if** < 1.1x against either.
- *H5 (memory, 1,000 open keep-alive connections):* Caddy and Traefik each use >= 5x Nginx's container memory. **Falsified if** either uses < 2x.

If the expected answer and the hypothesis are the same, this is a survey, not a Hard Numbers article. Redo the hypothesis.

## Measurement design

- **Stack (Docker Compose):** `proxy` (one of the three, pinned image, 1 CPU, 256 MB), `be1` + `be2` (`traefik/whoami`, pinned, 1 CPU each), `k6` (4 CPU, pinned). One proxy at a time; stock configs plus only the routing needed.
- **Metrics:** k6 writes one JSON line per request (status, error code, start/end time) for the reload, in-flight and restart tests; failed % = non-2xx or transport error / all requests in the test window, with failure kinds from k6 error codes. Throughput: k6 closed loop, 200 VUs, 30 s measured after 10 s warm-up, requests/s and p99. Memory: `docker stats` idle (20 s after start) and with 1,000 idle keep-alive connections held open.
- **Cells:** 3 proxies x 4 tests. **Repeats:** 3 rounds, order shuffled per round; first start of each proxy discarded as warm-up.
- **Stop rules:** stop and report on any error, an outlier that reappears, k6 above 80% of its CPU quota during throughput (load-generator bound), battery power, or swap growth > 1 GB.
- **Record in every row:** image versions, date, config hash, test, round, order. Save the raw k6 output of every run.
- **Reproducibility:** `run.py` is resumable, `analyze.py` regenerates every table from `results/runs.jsonl`.
