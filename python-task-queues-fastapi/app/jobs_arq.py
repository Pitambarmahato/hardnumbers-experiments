import os
from arq.connections import RedisSettings, create_pool
import common as c

REDIS = RedisSettings.from_dsn(c.BROKER_URL)


async def io(ctx, job_id): await c.aio_job(job_id)
async def cpu(ctx, job_id): await c.acpu_job(job_id)
async def long(ctx, job_id): await c.along_job(job_id)


class WorkerSettings:
    functions = [io, cpu, long]
    redis_settings = REDIS


if os.environ.get("ARQ_MAX_JOBS"):  # matched config only; default is arq's own (10)
    WorkerSettings.max_jobs = int(os.environ["ARQ_MAX_JOBS"])

_pool = None
async def enqueue(job, job_id):
    global _pool
    if _pool is None:
        _pool = await create_pool(REDIS)
    await _pool.enqueue_job(job, job_id)
