# sd-unique-id-primary-keys: UUIDv4 vs UUIDv7 vs bigint primary keys in Postgres 18

System Design Interview, chapter 7 (unique-ID generator). One table, four primary keys: `gen_random_uuid()` (v4),
`uuidv7()`, `bigint` identity, and an in-database Snowflake-style `bigint`. Article:
[UUIDv7 vs UUIDv4 in Postgres 18: Random Keys 4.8x Slower](https://hardnumbers.dev/articles/uuidv7-vs-uuidv4-in-postgres-18-random-keys-4-8x-slower).

| File | What it is |
|---|---|
| `PREREGISTRATION.md` | Hypotheses H1-H7 (locked 2026-12-12), probe, amendments A1-A4, outcome |
| `docker-compose.yml` | `postgres:18.7`, 2 CPUs, 2 GB, defaults except `max_connections=200` |
| `run.py` | One key, one repeat: S2a, S1 (to 20M rows), S2b, S3, S4 |
| `run_full.sh` | 5 repeats x 4 keys, order rotated, resumable |
| `analyze.py` | `analysis.json` + `tables.md`; judges H1-H7, with and without swapped runs |
| `check_article.py` | Checks the article's numbers against `analysis.json` |
| `make_figures.py` | Article figures and cover, from `analysis.json` |
| `results/` | One JSON per run; `excluded/` holds redone runs with `REASONS.json`; `smoke/`, probe files |

```bash
docker compose up -d --wait
python3 -m venv .venv && .venv/bin/pip install asyncpg==0.30.0
./run_full.sh                  # about 1.5 hours
.venv/bin/python3 analyze.py
```

Host swap and sleep both distort timings: `run.py` records the host's swap-outs per run; keep the machine on AC power
with the lid open (`caffeinate` cannot stop sleep with the lid closed on battery).
