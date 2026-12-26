"""One FastAPI app; the server under test is chosen by the container command (see run.py SERVERS)."""
import asyncio
import os
import uuid

from fastapi import FastAPI

app = FastAPI()
PAYLOAD = {"id": 1, "name": "hard numbers", "tags": ["a", "b", "c"], "ok": True}


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/json")
async def json_():
    return PAYLOAD


@app.get("/io")
async def io():
    await asyncio.sleep(0.05)  # stands in for a 50 ms database or HTTP call
    return PAYLOAD


@app.get("/slow")
async def slow(s: float = 5.0):
    # marker file: lets the runner see (across workers) that the slow requests have started; not part of the timing
    os.makedirs("/tmp/slow", exist_ok=True)
    open(f"/tmp/slow/{uuid.uuid4().hex}", "w").close()
    await asyncio.sleep(s)
    return {"slept": s}
