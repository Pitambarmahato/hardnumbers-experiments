from redis import Redis
from rq import Queue, Retry
import common as c

q = Queue(connection=Redis.from_url(c.BROKER_URL))


def io(job_id): c.io_job(job_id)
def cpu(job_id): c.cpu_job(job_id)
def long(job_id): c.long_job(job_id)

T = {"io": io, "cpu": cpu, "long": long}
def enqueue(job, job_id):
    q.enqueue(T[job], job_id, retry=Retry(max=3) if c.QCONF == "safe" else None)
