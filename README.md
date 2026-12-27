# Hard Numbers — Experiments

Reproducible code and raw results for every benchmark published on
[hardnumbers.dev](https://hardnumbers.dev).

One directory per published article. Each one contains the exact benchmark
script and the exact results JSON that the article's tables cite, so a
reader can either rerun the experiment on their own machine or audit the
underlying numbers without having to trust the writeup.

## Index

| Article | Experiment dir | What it measures |
| ------- | -------------- | ---------------- |
| [Qwen3 14B vs Llama 3.2 3B on Apple Silicon M2: An Honest Benchmark](https://hardnumbers.dev/articles/qwen3-14b-vs-llama-3-2-3b-on-apple-silicon-m2-an-honest-benc) | [`m2-benchmark/`](./m2-benchmark/) | Throughput, latency, accuracy on a small reasoning / math / code / instruction suite |
| [Local LLM Tool Calling for AI Agents: Qwen3 14B vs Llama 3.2 3B on Apple Silicon](https://hardnumbers.dev/articles/local-llm-tool-calling-for-ai-agents-qwen3-14b-vs-llama-3-2-3b-on-apple-silicon) | [`tool-calling-benchmark/`](./tool-calling-benchmark/) | JSON tool-call reliability (parse, schema-valid, tool-correct) on a 10-prompt agent suite |
| [MLX vs llama.cpp on Apple Silicon: Same Model, Two Engines](https://hardnumbers.dev/articles/mlx-vs-llama-cpp-on-apple-silicon-same-model-two-engines) | [`mlx-vs-llama-cpp/`](./mlx-vs-llama-cpp/) | Wall-time and decode throughput for Qwen3 14B 4-bit under Ollama (llama.cpp) vs mlx-lm, on chat / RAG / code workloads |
| [gpt-oss-20B vs Qwen3-14B vs Mistral-Small-24B: A Real Benchmark](https://hardnumbers.dev/articles/gpt-oss-20b-vs-qwen3-14b-vs-mistral-small-24b-a-real-benchmark) | [`open-weight-benchmark/`](./open-weight-benchmark/) | MMLU / GSM8K / HumanEval+ / IFEval accuracy + tokens/sec on 3 Apache 2.0 open-weight 14-24B models |
| MCP Server Token Cost in Claude Code: 10 Servers Measured (article not yet published) | [`mcp-tax/`](./mcp-tax/) | Context tokens added by 10 open-source MCP servers in Claude Code 2.1.278, with tool search on and off, single and stacked |
| Jev AI vs Local 7B Model: 476 Earnings Releases Tested (article not yet published) | [`earnings-release-ai-signal/`](./earnings-release-ai-signal/) | Next-session direction hit rate of Jev, a local 7B model and a keyword baseline on 476 SEC earnings releases, before and after the open |
| Humanizer skill vs a one-line prompt (article not yet published) | [`humanizer-benchmark/`](./humanizer-benchmark/) | Style (tell density), length, and survival of unsupported claims for blader/humanizer v3.1.0 vs a control prompt, 24 drafts, run in Claude Code |
| Caddy vs Nginx vs Traefik (article not yet published) | [`caddy-nginx-traefik/`](./caddy-nginx-traefik/) | Failed requests on config reload and backend stop, throughput and memory on default settings |
| Maker-checker and OTP under parallel requests (article not yet published) | [`maker-checker-otp/`](./maker-checker-otp/) | Double approval, OTP guessing, daily limit and edited amount across four Postgres designs |

## How to read this repo

- The **article** is on hardnumbers.dev — that's the human-readable writeup
  with the framing, the methodology summary, and the conclusions
- The **directory** here is the underlying evidence: the script that ran
  the experiment, and the raw JSON output that fed the tables in the article
- A new article on hardnumbers.dev is matched to a new directory here. If
  you can't find one, ping us — the article is misconfigured

## Reproduction standard

Every experiment in this repo:

1. **Runs locally** on a single consumer laptop. No cluster, no API budget.
2. **Deterministic** — `temperature=0`, fixed model versions, fixed prompts.
3. **Self-contained** — the script, the results, and a README are all in
   the same directory. No external data files.
4. **Honest** — if a model failed a task, the failure is in the JSON. We
   don't edit the output to make the numbers prettier.

## Hardware baseline

The first two experiments were both run on:

- Apple M2, 24 GB unified memory, macOS 15
- Ollama for model serving
- Python 3.12

If your hardware is meaningfully different, expect different throughput
numbers but the same correctness ranking in most cases.
