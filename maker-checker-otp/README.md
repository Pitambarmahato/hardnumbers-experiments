# maker-checker-otp

A toy maker-checker plus OTP approval flow on PostgreSQL 16.4 in four designs, under parallel requests.
Fake money, local database only. It is not a reconstruction of any bank incident. Run 27 December 2026.
Article not yet published.

```bash
docker compose run --rm run python run.py selftest
docker compose run --rm run python run.py matrix   # results/runs.jsonl
python3 analyze.py                                 # results/runs_analysis.json
```

`probe*` files are trial rows and are not used in any result.
