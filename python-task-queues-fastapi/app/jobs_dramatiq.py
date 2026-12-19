import dramatiq
from dramatiq.brokers.redis import RedisBroker
import common as c

broker = RedisBroker(url=c.BROKER_URL)
dramatiq.set_broker(broker)


@dramatiq.actor(actor_name="io")
def io(job_id): c.io_job(job_id)
@dramatiq.actor(actor_name="cpu")
def cpu(job_id): c.cpu_job(job_id)
@dramatiq.actor(actor_name="long")
def long(job_id): c.long_job(job_id)

T = {"io": io, "cpu": cpu, "long": long}
def enqueue(job, job_id): T[job].send(job_id)
