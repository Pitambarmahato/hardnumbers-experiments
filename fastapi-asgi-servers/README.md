# FastAPI under four ASGI servers: SIGTERM drain, rolling restart, memory, capacity

One FastAPI app served by Uvicorn, Gunicorn with Uvicorn workers, Granian and Hypercorn, each with 2 workers in a 2-CPU / 1 GB container. What happens to running and new requests on `docker stop`, failed requests during a rolling restart behind nginx, container memory, and the highest request rate each server holds.

Article: https://hardnumbers.dev/articles/uvicorn-vs-granian-vs-gunicorn-vs-hypercorn-sigterm-tested (once published).

## Layout

| Path | What |
|---|---|
| `docker-compose.yml` | app (server under test, 2 CPU, 1 GB), app1 + app2 + nginx 1.29 (rolling restart), k6 (4 CPU) |
| `Dockerfile`, `requirements.in/.txt` | Python 3.13-slim, wheels only, pinned |
| `app/main.py` | `/json`, `/io` (awaits 50 ms), `/slow` (5 s, writes a start marker), `/health` |
| `nginx.conf` | stock round robin over two replicas |
| `k6/ladder.js` | capacity step: constant arrival rate, 10 s warm-up + 30 s measured, fixed 1,000 VUs (amendment A4; `VUS` env only for the A5 follow-up) |
| `k6/deploy.js` | steady `/io` load plus 50 slow requests; one JSON line per request |
| `run.py` | `selftest`, `probe`, `matrix`, `a4`, `a5` (resumable; stops on battery or swap growth) |
| `analyze.py` | builds `results/analysis.json` and `results/tables.md`; scores H1-H5 as pre-registered |
| `make_figures.py`, `check_article.py` | article figures and cover from the data; checks the draft's numbers against `analysis.json` |
| `PREREGISTRATION.md` | hypotheses (locked 2026-12-19), design, amendments A1-A5, session log |
| `results/` | `runs.jsonl` (60 rows), `followup_granian.jsonl` (A5 follow-up, not scored), `k6/` (k6 summaries), `deploy/*.log.gz` (per-request lines for SIGTERM and rolling runs), `excluded/` (13 capacity rows set aside, with reasons), probe and run logs |

## Run

```bash
$ docker compose build
$ python3 run.py selftest
$ python3 run.py a4          # about 1 h 20 min: deploy/rolling/memory rounds 2-3 + capacity round 1
$ python3 run.py a5          # about 1 h 10 min: capacity rounds 2-3 + Granian /io follow-up
$ python3 analyze.py
```

`python3 run.py matrix` runs the original full design (3 rounds of everything). Needs Docker and Python 3 (standard library only for the runner; Pillow for `make_figures.py`, headless Chrome for the PNGs). Keep the host plugged in and quiet.

## Caveats

All tests have 3 rounds; capacity still varied up to 7x between rounds on this host. The load generator changed four times during the run (A1-A4 in `PREREGISTRATION.md`); rows from superseded setups are in `results/excluded/`. Server defaults only, HTTP/1.1, no TLS.
