# Python task queues behind FastAPI: worker crash, throughput, enqueue cost

Celery, Dramatiq, Taskiq, arq and RQ on the same Redis behind the same FastAPI app, plus FastAPI `BackgroundTasks`. What happens to running jobs when the worker is killed with `kill -9`, jobs per second for I/O and CPU jobs (default and tuned), and what enqueueing costs the API request.

Article: https://hardnumbers.dev/articles/celery-vs-dramatiq-vs-taskiq-vs-arq-vs-rq-worker-crash-test (once published).

## Layout

| Path | What |
|---|---|
| `docker-compose.yml` | redis (broker, 1 CPU), ledger (second redis, 0.5 CPU), api (FastAPI, 1 CPU), api-arq, worker / worker-arq (2 CPU, 1 GB), k6 |
| `Dockerfile`, `requirements*.in/.txt` | Python 3.13-slim, wheels only. arq gets its own image (`requirements-arq.txt`): arq 0.28.0 needs redis-py < 6, taskiq-redis 1.2.4 needs >= 8 |
| `app/` | `api.py` (enqueue routes, `/bg/{job}`, `/health`), `jobs_<lib>.py` per library, `common.py` (jobs + ledger), `enqueue.py` |
| `k6/load.js` | constant-arrival-rate load, 10 s warm-up + 30 s measured |
| `run.py` | `selftest`, `calibrate`, `probe`, `probe2`, `matrix` (3 rounds, shuffled, resumable; stops on battery, swap growth, ledger mismatch) |
| `analyze.py` | builds `results/analysis.json` and `results/tables.md`; scores H1-H5 as pre-registered |
| `followup_taskiq.py` | not pre-registered: watches Taskiq stream-broker recovery for 30 min after a kill |
| `make_figures.py`, `check_article.py` | article figures and cover from the data; checks the draft's numbers against `analysis.json` |
| `PREREGISTRATION.md` | hypotheses (locked 2026-12-19), design, amendments A1-A2, session log |
| `results/` | `runs.jsonl` (126 rows), `ledgers/` (per-crash ledger dumps), `k6/` (k6 summaries), probes, logs, `followup_taskiq_stream.json` |

## Run

```bash
$ docker compose build && docker compose build api-arq worker-arq
$ python3 run.py selftest
$ python3 run.py matrix      # about 2 h 45 min, resumable
$ python3 analyze.py
$ python3 followup_taskiq.py # about 30 min
```

Needs Docker and Python 3 (standard library only for the runner; Pillow for `make_figures.py`, headless Chrome for the PNGs). Keep the host plugged in and quiet.
