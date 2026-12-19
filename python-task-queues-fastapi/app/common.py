"""Shared job bodies and the ledger. Every job records its finish (`runs`); the crash job also records its start (`starts`)."""
import os, time
import redis
import redis.asyncio as aredis

BROKER_URL = os.environ.get("BROKER_URL", "redis://redis:6379/0")
LEDGER_URL = os.environ.get("LEDGER_URL", "redis://ledger:6379/0")
QCONF = os.environ.get("QCONF", "default")
CPU_ITERS = int(os.environ.get("CPU_ITERS", "600000"))  # calibrated 2026-12-19: 20 ms median on one core in the worker container
IO_S, LONG_S = 0.05, 2.0

_l = None
_al = {}


def _ledger():
    global _l
    if _l is None:  # lazily, so forked worker processes each open their own connection
        _l = redis.Redis.from_url(LEDGER_URL)
    return _l


def mark(job_id: str, field: str) -> None:
    p = _ledger().pipeline(transaction=False)
    p.hincrby(field, job_id, 1)
    p.hset(field + "_at", job_id, repr(time.time()))
    p.execute()


async def amark(job_id: str, field: str) -> None:
    pid = os.getpid()  # one client per process (taskiq forks workers)
    if pid not in _al:
        _al[pid] = aredis.Redis.from_url(LEDGER_URL)
    p = _al[pid].pipeline(transaction=False)
    p.hincrby(field, job_id, 1)
    p.hset(field + "_at", job_id, repr(time.time()))
    await p.execute()


def cpu_work() -> int:
    x = 0
    for i in range(CPU_ITERS):
        x += i * i
    return x


# sync bodies (Celery, Dramatiq, RQ, BackgroundTasks): time.sleep, as their docs show
def io_job(job_id): time.sleep(IO_S); mark(job_id, "runs")
def cpu_job(job_id): cpu_work(); mark(job_id, "runs")
def long_job(job_id): mark(job_id, "starts"); time.sleep(LONG_S); mark(job_id, "runs")


# async bodies (Taskiq, arq): asyncio.sleep; CPU work runs inline on the event loop, as a plain async def would
async def aio_job(job_id):
    import asyncio
    await asyncio.sleep(IO_S); await amark(job_id, "runs")
async def acpu_job(job_id): cpu_work(); await amark(job_id, "runs")
async def along_job(job_id):
    import asyncio
    await amark(job_id, "starts"); await asyncio.sleep(LONG_S); await amark(job_id, "runs")
