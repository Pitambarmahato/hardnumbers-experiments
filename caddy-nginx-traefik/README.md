# caddy-nginx-traefik

Nginx 1.29.8, Caddy 2.11.9 and Traefik 3.8.3 on default settings, two backends, Docker: config reload under load,
in-flight requests, one backend stopped, throughput, memory. Run 26-27 December 2026. Article not yet published.

```bash
python3 run.py selftest
python3 run.py matrix    # 45 cells, writes results/runs.jsonl
python3 analyze.py       # results/analysis.json and results/tables.md
```

`results/runs.jsonl` has one row per test run. Raw per-request k6 logs (about 134 MB) are not included;
a new run writes them to `results/raw/`. `probe*.jsonl` are trial rows and are not used in any result.
