from taskiq_redis import ListQueueBroker, RedisStreamBroker
import common as c

# default = RedisStreamBroker (taskiq-redis README quick start); "list" = ListQueueBroker extra cell (no acks)
broker = ListQueueBroker(url=c.BROKER_URL) if c.QCONF == "list" else RedisStreamBroker(url=c.BROKER_URL)


@broker.task(task_name="io")
async def io(job_id: str): await c.aio_job(job_id)
@broker.task(task_name="cpu")
async def cpu(job_id: str): await c.acpu_job(job_id)
@broker.task(task_name="long")
async def long(job_id: str): await c.along_job(job_id)

T = {"io": io, "cpu": cpu, "long": long}
async def enqueue(job, job_id): await T[job].kiq(job_id)
