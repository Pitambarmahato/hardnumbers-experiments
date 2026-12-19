from celery import Celery
import common as c

app = Celery("hnq", broker=c.BROKER_URL)
if c.QCONF in ("safe", "safe_vt60"):
    app.conf.task_acks_late = True
    app.conf.task_reject_on_worker_lost = True
if c.QCONF == "safe_vt60":  # extra cell: shorter Redis visibility timeout (default 1 h)
    app.conf.broker_transport_options = {"visibility_timeout": 60}


@app.task(name="io")
def io(job_id): c.io_job(job_id)
@app.task(name="cpu")
def cpu(job_id): c.cpu_job(job_id)
@app.task(name="long")
def long(job_id): c.long_job(job_id)

T = {"io": io, "cpu": cpu, "long": long}
def enqueue(job, job_id): T[job].delay(job_id)
