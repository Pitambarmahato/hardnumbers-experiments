# py315-fastapi

FastAPI on CPython 3.15.2: standard vs JIT vs free-threaded, 5 endpoints, Dockerized.
Article: "FastAPI on Python 3.15: JIT vs Free-Threading Tested" (hardnumbers.dev).

## Setups

| Name | Python | Processes |
|---|---|---|
| `gil-1` | standard | 1 |
| `jit-1` | standard, `PYTHON_JIT=1` | 1 |
| `ft-1` | free-threaded (`3.15.2t`) | 1 |
| `gil-4` | standard | 4 |
| `jit-4` | standard, `PYTHON_JIT=1` | 4 |

Server limits: 4 CPUs, 2 GB. Postgres 16.4: 2 CPUs. Load generator ([oha](https://github.com/hatoo/oha) 1.16.0): 2 CPUs.
Endpoints: `json`, `validate` (Pydantic), `db` (asyncpg, pool of 10), `cpu-def` and `cpu-async` (same pure-Python loop in a `def` and an `async def`).
Before timing, `run.py` asks each server for its GIL and JIT state through `/info` and stops if it is wrong.

Pinned: fastapi 0.165.2, pydantic 2.14.4, uvicorn 0.55.0, uvloop 0.23.0, httptools 0.9.0, asyncpg 0.32.0
(`requirements.txt`). Python comes from uv inside the image (`Dockerfile`).

## Run

```bash
python3 run.py --quick         # 5 s runs, 1 repeat, concurrency 50 (writes results/quick.json)
python3 run.py                 # full matrix: 5 setups x 5 endpoints x 3 concurrency (10, 50, 200) x 5 repeats x 30 s (about 3.5 h)
python3 analyze.py             # tables from results/results.json
python3 rerun_odd.py           # rerun groups with a repeat >15% from the median (needs AC power; waits on battery)
python3 analyze_final.py       # merged tables: clean rerun where it exists, first run elsewhere
python3 make_figures.py        # figures/*.png from results/final.json
```

Keep the machine on AC power, lid open and idle; do not let it sleep.

## Files in `results/`

| File | What |
|---|---|
| `results.json` | first full run, 375 runs, 0 failed requests |
| `rerun.json` | clean rerun of 14 groups on AC power, 70 runs, each with UTC time, power source, wall time |
| `rerun-attempt1-partial.json` | an interrupted rerun attempt; only the 5 AC runs of `gil-1 cpu-async 10` were used |
| `final.json`, `final-tables.md` | merged medians used in the article |
| `tables.md` | tables from the first run only |
| `quick.json` | short harness check, not results |

## Caveats

- The first run was interrupted by two laptop sleeps and some time on battery. The rerun changed 4-process medians by 1% to 52%.
  4-process groups without a rerun (marked `*` in `final-tables.md`) probably understate.
- One machine, Docker on a laptop with fast and slow cores. A Linux server may differ.
- The free-threaded build runs one thread slower than standard Python on this loop. The cause is not known.
- Hypotheses were written before the first timing run (see the keyword brief in the main repo, `docs/kw-python315-fastapi.md`).
