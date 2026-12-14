# llm-observability-overhead: Langfuse vs Phoenix vs OpenLIT, overhead and lost traces

Self-hosted LLM observability backends, each fed by its own documented Python setup, in front of a fake
OpenAI-compatible LLM (200 ms, fixed tokens, counts what it serves). Article:
[Langfuse vs Phoenix vs OpenLIT: Overhead and Lost Traces](https://hardnumbers.dev/articles/langfuse-vs-phoenix-vs-openlit-overhead-and-lost-traces).

| Path | What it is |
|---|---|
| `PREREGISTRATION.md` | Question, hypotheses H1-H6 (locked 2026-12-13), amendment A1, harness correction, handoff log, outcome |
| `fake_llm/server.py` | Fake chat-completions endpoint; `GET /stats` is the ground truth for calls made |
| `run.py` | One setup x one scenario (steady, outage, pause, kill) x one repeat; counts stored traces per backend |
| `run_full.sh` | 3 repeats, one backend running at a time, waits for AC power, resumable |
| `analyze.py` | `analysis.json` + `tables.md`; judges H1-H6 |
| `check_article.py`, `make_figures.py` | Article number check; figures and cover from `analysis.json` |
| `langfuse/`, `openlit/` | Compose files as used (ports bound to 127.0.0.1). Create your own `.env` with random secrets; see below |
| `results/` | `runs.jsonl`, per-call rows, `excluded/` with reasons, `smoke/` (probe and smoke runs) |

Setup (one venv per tool, because openlit 1.45.0 requires openai <3):
```bash
uv venv .venv-phoenix && uv pip install --python .venv-phoenix/bin/python3 aiohttp==3.14.5 openai==3.68.0 \
  opentelemetry-sdk==1.46.1 opentelemetry-exporter-otlp-proto-http==1.46.1 arize-phoenix-otel==0.17.3 openinference-instrumentation-openai==0.1.80
uv venv .venv-langfuse && uv pip install --python .venv-langfuse/bin/python3 aiohttp==3.14.5 openai==3.68.0 opentelemetry-sdk==1.46.1 langfuse==5.3.0
uv venv .venv-openlit && uv pip install --python .venv-openlit/bin/python3 aiohttp==3.14.5 openai==2.54.0 opentelemetry-sdk==1.46.1 openlit==1.45.0
docker run -d --name hn-phoenix -p 127.0.0.1:6006:6006 -e PHOENIX_ENABLE_AUTH=false --memory 2g --cpus 2 arizephoenix/phoenix:version-23.0.0
# langfuse/.env and openlit/.env: random secrets (never commit them); then `docker compose up -d` in each folder
./run_full.sh && .venv-phoenix/bin/python3 analyze.py
```
Keep the machine on AC power with the lid open: a sleeping host stalls the run (it happened once; see PREREGISTRATION.md).
