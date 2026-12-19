"""Enqueue N jobs with a library's own client. Usage: python enqueue.py <lib> <job> <n>. Prints JSON."""
import asyncio, importlib, json, sys, time

lib, job, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
m = importlib.import_module("jobs_" + lib)
ids = [f"{job}-{i:06d}" for i in range(n)]
t = time.perf_counter()
if lib in ("taskiq", "arq"):
    async def main():
        if lib == "taskiq":
            await m.broker.startup()
        for i in ids:
            await m.enqueue(job, i)
        if lib == "taskiq":
            await m.broker.shutdown()
    asyncio.run(main())
else:
    for i in ids:
        m.enqueue(job, i)
print(json.dumps({"lib": lib, "job": job, "n": n, "enqueue_s": round(time.perf_counter() - t, 4)}))
