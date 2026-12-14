#!/usr/bin/env python3
"""Fake OpenAI-compatible chat endpoint: fixed delay, fixed tokens, no model. It counts what it served, so the number
of LLM calls is known exactly without trusting any monitoring tool.
  .venv/bin/python3 fake_llm/server.py [--port 18080] [--delay-ms 200]
POST /v1/chat/completions (non-streaming), GET /stats -> {"served": n}, POST /reset."""
import argparse, asyncio, time

from aiohttp import web

STATE = {"served": 0}
COMPLETION = "word " * 99 + "end"  # 100 completion tokens, by construction of the usage block below


async def chat(request: web.Request) -> web.Response:
    body = await request.json()
    await asyncio.sleep(request.app["delay"])
    STATE["served"] += 1
    return web.json_response({
        "id": f"chatcmpl-fake-{STATE['served']}", "object": "chat.completion", "created": int(time.time()),
        "model": body.get("model", "fake-model"),
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": COMPLETION}}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 100, "total_tokens": 150},
    })


async def stats(_):
    return web.json_response(STATE)


async def reset(_):
    STATE["served"] = 0
    return web.json_response(STATE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--delay-ms", type=int, default=200)
    a = ap.parse_args()
    app = web.Application()
    app["delay"] = a.delay_ms / 1000
    app.add_routes([web.post("/v1/chat/completions", chat), web.get("/stats", stats), web.post("/reset", reset)])
    web.run_app(app, host="127.0.0.1", port=a.port, print=None, access_log=None)


if __name__ == "__main__":
    main()
