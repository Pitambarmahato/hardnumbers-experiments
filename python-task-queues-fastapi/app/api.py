"""FastAPI app: one enqueue endpoint per library, written the way each library's docs and common tutorials show
(sync clients called directly inside async def), plus BackgroundTasks and a health check.
API_LIBS picks the libraries this image has (arq lives in its own image)."""
import importlib, os, uuid
from contextlib import asynccontextmanager
from fastapi import BackgroundTasks, FastAPI
import common as c

LIBS = os.environ.get("API_LIBS", "celery,dramatiq,rq,taskiq").split(",")
J = {lib: importlib.import_module("jobs_" + lib) for lib in LIBS}


@asynccontextmanager
async def lifespan(app):
    if "taskiq" in J:
        await J["taskiq"].broker.startup()
    yield
    if "taskiq" in J:
        await J["taskiq"].broker.shutdown()

app = FastAPI(lifespan=lifespan)
nid = lambda: uuid.uuid4().hex


@app.post("/enqueue/celery")
async def e_celery(job: str = "io"): J["celery"].enqueue(job, nid()); return {"ok": 1}
@app.post("/enqueue/dramatiq")
async def e_dramatiq(job: str = "io"): J["dramatiq"].enqueue(job, nid()); return {"ok": 1}
@app.post("/enqueue/rq")
async def e_rq(job: str = "io"): J["rq"].enqueue(job, nid()); return {"ok": 1}
@app.post("/enqueue/taskiq")
async def e_taskiq(job: str = "io"): await J["taskiq"].enqueue(job, nid()); return {"ok": 1}
@app.post("/enqueue/arq")
async def e_arq(job: str = "io"): await J["arq"].enqueue(job, nid()); return {"ok": 1}


@app.post("/bg/{job}")
async def bg(job: str, background_tasks: BackgroundTasks):
    background_tasks.add_task({"io": c.io_job, "cpu": c.cpu_job}[job], nid())  # sync def: runs in the threadpool
    return {"ok": 1}


@app.get("/health")
async def health(): return {"ok": True}
