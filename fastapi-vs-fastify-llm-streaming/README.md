# FastAPI vs Fastify as an LLM token relay (SSE and WebSocket)

How many concurrent LLM token streams one FastAPI process and one Fastify process hold on 1 CPU core, what each adds to the time to first token, and whether the docs-style default code stops the upstream LLM call when the client hangs up.

Article: https://hardnumbers.dev/articles/fastapi-sse-websocket-fastify-llm-streaming (once published).

## Layout

| Path | What |
|---|---|
| `docker-compose.yml` | fake-llm (2 CPU), fastapi (1 CPU), fastify (1 CPU), loadgen (2 CPU); one relay runs at a time |
| `fake_llm/` | Go, OpenAI-style streaming endpoint: 300 chunks, one every 20 ms; logs per-request chunks sent and end time (`/stats?full=1`) |
| `loadgen/` | Go, N concurrent streams over SSE, WebSocket or straight to fake-llm; per-answer rows, TTFT and token-gap histograms |
| `fastapi_app/` | FastAPI 0.168.1 on uvicorn 0.57.0, `fastapi.sse.EventSourceResponse` and `@app.websocket`, httpx upstream |
| `fastify_app/` | Fastify 5.12.10, `@fastify/sse` 0.6.4, `@fastify/websocket` 11.3.8, `fetch` upstream. `/ws-abort` is the follow-up fix (AbortController), added after the locked run; `/sse` and `/ws` behave as during the run (the `signal` argument is `undefined` there) |
| `run.py` | `selftest`, `probe`, `matrix` (3 rounds, resumable), `followup` |
| `analyze.py` | builds `results/analysis.json` and `results/tables.md`; scores H1-H5 as pre-registered |
| `make_figures.py`, `check_article.py` | article figures/cover from the data; checks the draft's numbers against `analysis.json` |
| `PREREGISTRATION.md` | hypotheses (locked 2026-12-16), measurement design, amendments A1-A2, session log |
| `results/` | `runs.jsonl` (146 load + 12 disconnect cells), `followup.jsonl`, `probe*.jsonl`, `answers/` per-answer rows, `excluded/` with `REASONS.md`, logs |

## Run

```bash
$ docker compose --profile fastapi --profile fastify --profile tools build
$ python3 run.py selftest
$ python3 run.py matrix      # about 3.5 h; needs a quiet host
$ python3 analyze.py
```

Needs Docker and Python 3 (standard library only). The host must stay quiet: the run stops itself if the no-framework baseline fails a step.
