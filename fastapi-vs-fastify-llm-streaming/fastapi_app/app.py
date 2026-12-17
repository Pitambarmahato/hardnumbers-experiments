"""FastAPI relay: browser <- (SSE | WebSocket) <- this app <- streaming LLM API.

Written the way the FastAPI docs show it (fastapi.sse.EventSourceResponse,
@app.websocket). No extra client-disconnect handling: the default behaviour
is what the experiment tests.
"""
import json
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, WebSocket
from fastapi.sse import EventSourceResponse, ServerSentEvent

UPSTREAM = os.environ["UPSTREAM"]
BODY = {"model": "fake", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(app):
    global client
    # httpx defaults to 100 pooled connections; lifted so the pool is not the limit
    # (Node's fetch has no per-origin cap by default).
    client = httpx.AsyncClient(
        limits=httpx.Limits(max_connections=None, max_keepalive_connections=None),
        timeout=httpx.Timeout(30.0),
    )
    yield
    await client.aclose()


app = FastAPI(lifespan=lifespan)


async def tokens(rid: str):
    async with client.stream("POST", UPSTREAM, json=BODY, headers={"x-request-id": rid}) as r:
        async for line in r.aiter_lines():
            if line.startswith("data: "):
                data = line[6:]
                if data == "[DONE]":
                    return
                yield json.loads(data)["choices"][0]["delta"]["content"]


@app.get("/sse", response_class=EventSourceResponse)
async def sse(rid: str = "-"):
    async for t in tokens(rid):
        yield ServerSentEvent(raw_data=t)
    yield ServerSentEvent(raw_data="[DONE]")


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    while True:
        rid = await websocket.receive_text()
        async for t in tokens(rid):
            await websocket.send_text(t)
        await websocket.send_text("[DONE]")
