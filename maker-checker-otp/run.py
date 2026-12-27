"""Maker-checker + OTP under parallel requests, four designs. Toy service, fake money, local Postgres only.
Usage (inside compose): python run.py selftest | probe | matrix. One JSON row per trial in results/."""
import asyncio
import json
import random
import sys
import time

import asyncpg

DSN = "postgresql://bench:bench@pg:5432/bench"
DESIGNS = ("naive", "guard", "serializable", "hardened")
MAX_ATTEMPTS, DAILY_LIMIT, AMOUNT, CODE = 5, 500, 100, "424242"

SCHEMA = """
DROP TABLE IF EXISTS transfers, ledger, daily;
CREATE TABLE transfers (id int PRIMARY KEY, maker text, amount int, status text, otp text, otp_used bool, attempts int);
CREATE TABLE ledger (transfer_id int, amount int);
CREATE TABLE daily (used int);
"""


class Db:
    def __init__(self, pool, design):
        self.pool, self.design, self.compared = pool, design, 0

    async def reset(self, n=1, limit=10**9):
        await self.pool.execute("TRUNCATE transfers, ledger, daily")
        await self.pool.executemany("INSERT INTO transfers VALUES ($1,'maker',$2,'pending',$3,false,0)",
                                    [(i, AMOUNT, CODE) for i in range(n)])
        await self.pool.execute("INSERT INTO daily VALUES (0)")
        self.limit, self.compared = limit, 0

    async def view(self, tid):  # what the checker is shown before approving
        return await self.pool.fetchval("SELECT amount FROM transfers WHERE id=$1", tid)

    async def edit(self, tid, amount):  # maker changes a pending transfer
        await self.pool.execute("UPDATE transfers SET amount=$2 WHERE id=$1 AND status='pending'", tid, amount)

    async def approve(self, tid, code, shown, checker="checker"):
        """Returns ok | rejected | wrong_code | error."""
        try:
            async with self.pool.acquire() as c:
                iso = "serializable" if self.design == "serializable" else "read_committed"
                tx = c.transaction(isolation=iso)
                await tx.start()
                fn = self._hardened if self.design == "hardened" else self._checked
                try:
                    out = await fn(c, tid, code, shown, checker)
                except BaseException:
                    await tx.rollback()
                    raise
                if out in ("ok", "wrong_code"):
                    await tx.commit()  # a failed commit has already ended the transaction
                else:
                    await tx.rollback()
                return out
        except (asyncpg.SerializationError, asyncpg.DeadlockDetectedError):
            return "error"

    async def _checked(self, c, tid, code, shown, checker):  # naive, guard, serializable: check in the app, then write
        t = await c.fetchrow("SELECT * FROM transfers WHERE id=$1", tid)
        if t["status"] != "pending" or t["attempts"] >= MAX_ATTEMPTS or t["otp_used"] or t["maker"] == checker:
            return "rejected"
        self.compared += 1
        if code != t["otp"]:
            await c.execute("UPDATE transfers SET attempts=$2 WHERE id=$1", tid, t["attempts"] + 1)
            return "wrong_code"
        used = await c.fetchval("SELECT coalesce(sum(amount),0) FROM ledger")
        if used + t["amount"] > self.limit:
            return "rejected"
        only_pending = " AND status='pending'" if self.design == "guard" else ""
        done = await c.execute("UPDATE transfers SET status='approved', otp_used=true WHERE id=$1" + only_pending, tid)
        if done == "UPDATE 0":
            return "rejected"
        await c.execute("INSERT INTO ledger VALUES ($1,$2)", tid, t["amount"])
        return "ok"

    async def _hardened(self, c, tid, code, shown, checker):  # every check is a conditional write
        t = await c.fetchrow("UPDATE transfers SET attempts=attempts+1 WHERE id=$1 AND status='pending' AND NOT otp_used "
                             "AND attempts<$2 AND maker<>$3 RETURNING otp, amount", tid, MAX_ATTEMPTS, checker)
        if t is None:
            return "rejected"
        self.compared += 1
        if code != t["otp"]:
            return "wrong_code"  # committed: the attempt counts
        if t["amount"] != shown:
            return "rejected"
        await c.execute("UPDATE transfers SET status='approved', otp_used=true WHERE id=$1", tid)
        if await c.execute("UPDATE daily SET used=used+$1 WHERE used+$1<=$2", t["amount"], self.limit) == "UPDATE 0":
            return "rejected"
        await c.execute("INSERT INTO ledger VALUES ($1,$2)", tid, t["amount"])
        return "ok"

    async def ledger(self):
        return await self.pool.fetchrow("SELECT count(*) n, coalesce(sum(amount),0) total FROM ledger")


def tally(outs):
    return {k: outs.count(k) for k in sorted(set(outs))}


async def t1(db):  # 50 parallel approvals of one transfer
    await db.reset()
    outs = await asyncio.gather(*[db.approve(0, CODE, AMOUNT) for _ in range(50)])
    return {"executions": (await db.ledger())["n"], "outcomes": tally(outs)}


async def t2(db):  # 200 parallel wrong codes against a lockout of 5
    await db.reset()
    outs = await asyncio.gather(*[db.approve(0, f"{i:06d}", AMOUNT) for i in range(200)])
    stored = await db.pool.fetchval("SELECT attempts FROM transfers WHERE id=0")
    return {"compared": db.compared, "stored_attempts": stored, "outcomes": tally(outs)}


async def t3(db):  # 50 parallel valid transfers against a daily limit of 500
    await db.reset(n=50, limit=DAILY_LIMIT)
    outs = await asyncio.gather(*[db.approve(i, CODE, AMOUNT) for i in range(50)])
    return {"moved": (await db.ledger())["total"], "outcomes": tally(outs)}


async def t4(db):  # maker edits the amount while the checker approves what was shown
    await db.reset()
    shown = await db.view(0)

    async def later(coro):
        await asyncio.sleep(random.random() * 0.005)
        return await coro

    _, out = await asyncio.gather(later(db.edit(0, 9999)), later(db.approve(0, CODE, shown)))
    moved = (await db.ledger())["total"]
    return {"moved": moved, "shown": shown, "mismatch": int(moved not in (0, shown)), "outcomes": tally([out])}


async def t5(db, n=2000, workers=50):  # honest traffic: distinct transfers
    await db.reset(n=n)
    ids, outs = iter(range(n)), []

    async def worker():
        for i in ids:
            outs.append(await db.approve(i, CODE, AMOUNT))

    start = time.perf_counter()
    await asyncio.gather(*[worker() for _ in range(workers)])
    secs = time.perf_counter() - start
    return {"ok_per_s": round(outs.count("ok") / secs, 1), "error_rate": round(outs.count("error") / n, 4), "outcomes": tally(outs)}


TESTS = {"T1": t1, "T2": t2, "T3": t3, "T4": t4, "T5": t5}


async def selftest(pool):
    for d in DESIGNS:  # one request at a time, every design must behave
        db = Db(pool, d)
        await db.reset()
        assert await db.approve(0, CODE, AMOUNT, checker="maker") == "rejected"
        assert [await db.approve(0, "000000", AMOUNT) for _ in range(6)] == ["wrong_code"] * 5 + ["rejected"], d
        await db.reset()
        assert [await db.approve(0, CODE, AMOUNT) for _ in range(2)] == ["ok", "rejected"], d
        await db.reset(n=6, limit=DAILY_LIMIT)
        assert [await db.approve(i, CODE, AMOUNT) for i in range(6)] == ["ok"] * 5 + ["rejected"], d
        print(d, "OK")
    print("SELFTEST PASS")


async def matrix(pool, path, rounds, trials, t5_trials):
    with open(path, "w") as f:
        for rnd in range(1, rounds + 1):
            cells = [(d, t) for d in DESIGNS for t in TESTS]
            random.Random(rnd).shuffle(cells)
            for d, t in cells:
                db = Db(pool, d)
                if t == "T5":
                    await TESTS[t](db, n=500)  # warm-up, discarded
                for i in range(t5_trials if t == "T5" else trials):
                    f.write(json.dumps({"round": rnd, "design": d, "test": t, "trial": i, **await TESTS[t](db)}) + "\n")
                f.flush()
                print(rnd, d, t, flush=True)


async def main(cmd):
    c = await asyncpg.connect(DSN)
    await c.execute(SCHEMA)
    meta = {"postgres": await c.fetchval("SHOW server_version"), "asyncpg": asyncpg.__version__, "python": sys.version.split()[0]}
    await c.close()
    async with asyncpg.create_pool(DSN, min_size=200, max_size=200) as pool:
        if cmd == "selftest":
            await selftest(pool)
        else:
            json.dump(meta, open("results/versions.json", "w"))
            args = {"probe": ("results/probe.jsonl", 2, 10, 1), "matrix": ("results/runs.jsonl", 3, 100, 3)}[cmd]
            await matrix(pool, *args)
    print(json.dumps(meta))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
