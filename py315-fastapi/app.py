import os
import random
import sys
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI
from pydantic import BaseModel, Field


class Body(BaseModel):
    name: str = Field(min_length=1)
    age: int = Field(ge=0, le=150)
    tags: list[str]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await asyncpg.create_pool(os.environ["PG_URL"], min_size=1, max_size=10)
    yield
    await app.state.pool.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# Pure Python on purpose: C-level work (hashlib etc.) would hide what the JIT and the GIL do.
def work(n: int = 30_000) -> int:
    total = 0
    for i in range(n):
        total = (total + i * i) % 1_000_003
    return total


@app.get("/info")
async def info():
    return {"version": sys.version.split()[0], "gil": sys._is_gil_enabled(), "jit": sys._jit.is_enabled()}


@app.get("/json")
async def json_ep():
    return {"message": "ok", "n": 42}


@app.post("/validate")
async def validate(body: Body):
    return {"ok": True, "name": body.name, "tags": len(body.tags)}


@app.get("/db")
async def db():
    row = await app.state.pool.fetchrow("SELECT id, name, value FROM items WHERE id = $1", random.randint(1, 1000))
    return dict(row)


@app.get("/cpu-def")
def cpu_def():
    return {"v": work()}


@app.get("/cpu-async")
async def cpu_async():
    return {"v": work()}
