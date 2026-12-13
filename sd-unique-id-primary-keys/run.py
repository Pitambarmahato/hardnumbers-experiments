#!/usr/bin/env python3
"""One variant, one repeat: S2a (concurrent inserts, fresh table) -> S1 (growth curve to --rows) -> S2b (concurrent
inserts on the big table) -> S3 (point lookups, 90% on the newest 10% of rows). Pre-registration:
docs/kw-sd-unique-id-primary-keys.md (locked 2026-12-12). Postgres is restarted before each run so every variant starts
with cold buffers. Usage:
  .venv/bin/python3 run.py --variant uuidv4 --rep 0 [--rows 20000000] [--only s1]
"""
import argparse, asyncio, json, platform, random, statistics as st, subprocess, time
from datetime import datetime, timezone
from pathlib import Path

import asyncpg

HERE = Path(__file__).parent
DSN = "postgresql://bench:bench@127.0.0.1:15434/bench"
IMAGE = "postgres:18.7"

# Instagram-style in-database Snowflake: 41-bit ms since 2026-01-01, 10-bit worker, 12-bit sequence.
# shortcut: the sequence wraps every 4,096 ids, so >4,096 ids in one ms could repeat a key; the driver stays far below.
SNOWFLAKE_FN = """
CREATE SEQUENCE IF NOT EXISTS snowflake_seq;
CREATE OR REPLACE FUNCTION snowflake_id() RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE ms bigint := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint - 1767225600000;
BEGIN
  RETURN (ms << 22) | (1 << 12) | (nextval('snowflake_seq') % 4096);
END $$;"""
KEYS = {
    "uuidv4": "id uuid PRIMARY KEY DEFAULT gen_random_uuid()",
    "uuidv7": "id uuid PRIMARY KEY DEFAULT uuidv7()",
    "bigint": "id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY",
    "snowflake": "id bigint PRIMARY KEY DEFAULT snowflake_id()",
}
COLS = "created_at timestamptz NOT NULL, user_id int NOT NULL, amount numeric(10,2) NOT NULL, note text NOT NULL"
BATCH_SQL = ("INSERT INTO orders (created_at, user_id, amount, note) SELECT now(), (random()*1000000)::int, "
             "round((random()*1000)::numeric, 2), md5(random()::text) || md5(random()::text) FROM generate_series(1, $1)")
ROW_SQL = "INSERT INTO orders (created_at, user_id, amount, note) VALUES (now(), $1, $2, $3)"
BATCH, STEP = 1000, 1_000_000
STATS_SQL = """SELECT (SELECT wal_bytes FROM pg_stat_wal)::bigint AS wal_bytes, (SELECT wal_fpi FROM pg_stat_wal) AS wal_fpi,
  pg_relation_size('orders_pkey') AS idx_bytes, pg_relation_size('orders') AS heap_bytes,
  coalesce((SELECT idx_blks_hit FROM pg_statio_user_indexes WHERE indexrelname = 'orders_pkey'), 0) AS idx_hit,
  coalesce((SELECT idx_blks_read FROM pg_statio_user_indexes WHERE indexrelname = 'orders_pkey'), 0) AS idx_read,
  (SELECT num_timed + num_requested FROM pg_stat_checkpointer) AS checkpoints"""


def swapouts():
    """Host (macOS) swap-out page count; a run that swaps is flagged and re-run (machine gate)."""
    line = next(l for l in sh("vm_stat").splitlines() if l.startswith("Swapouts"))
    return int(line.split()[-1].rstrip("."))


def sh(*cmd):
    return subprocess.run(cmd, cwd=HERE, check=True, capture_output=True, text=True).stdout


async def connect():
    for _ in range(60):
        try:
            return await asyncpg.connect(DSN)
        except (OSError, asyncpg.CannotConnectNowError):
            await asyncio.sleep(1)
    raise TimeoutError("postgres did not come up")


async def restart_and_reset(variant):
    sh("docker", "compose", "restart", "pg")
    c = await connect()
    await c.execute(SNOWFLAKE_FN)
    await c.execute(f"DROP TABLE IF EXISTS orders; CREATE TABLE orders ({KEYS[variant]}, {COLS})")
    await c.execute("CHECKPOINT")
    return c


async def stats(c):
    return dict(await c.fetchrow(STATS_SQL))


async def s1(c, rows):
    steps, prev, t_prev = [], await stats(c), time.perf_counter()
    for done in range(BATCH, rows + 1, BATCH):
        await c.execute(BATCH_SQL, BATCH)  # one autocommit statement = one 1,000-row transaction
        if done % STEP == 0:
            now, t = await stats(c), time.perf_counter()
            dt_ = t - t_prev
            steps.append({"rows": done, "seconds": round(dt_, 3), "rows_per_s": round(STEP / dt_, 1),
                          "wal_bytes_per_row": round((now["wal_bytes"] - prev["wal_bytes"]) / STEP, 1),
                          "wal_fpi": now["wal_fpi"] - prev["wal_fpi"],
                          "idx_bytes": now["idx_bytes"], "heap_bytes": now["heap_bytes"],
                          "idx_blks_read": now["idx_read"] - prev["idx_read"], "idx_blks_hit": now["idx_hit"] - prev["idx_hit"],
                          "checkpoints": now["checkpoints"] - prev["checkpoints"]})
            print(json.dumps(steps[-1]), flush=True)
            prev, t_prev = now, time.perf_counter()
    return steps


async def s2(seconds=60, clients=32):
    pool = await asyncpg.create_pool(DSN, min_size=clients, max_size=clients)
    lat, stop = [], time.perf_counter() + seconds

    async def worker(seed):
        rng = random.Random(seed)
        async with pool.acquire() as c:
            while time.perf_counter() < stop:
                t = time.perf_counter()
                await c.execute(ROW_SQL, rng.randrange(1_000_000), round(rng.random() * 1000, 2), "%032x" % rng.getrandbits(256))
                lat.append(time.perf_counter() - t)

    t0 = time.perf_counter()
    await asyncio.gather(*(worker(i) for i in range(clients)))
    wall = time.perf_counter() - t0
    await pool.close()
    lat.sort()
    return {"clients": clients, "seconds": round(wall, 2), "inserts": len(lat), "inserts_per_s": round(len(lat) / wall, 1),
            "p50_ms": round(1000 * lat[len(lat) // 2], 3), "p99_ms": round(1000 * lat[int(len(lat) * 0.99)], 3)}


async def s3(c, lookups=100_000, clients=8, seed=0):
    pages = await c.fetchval("SELECT pg_relation_size('orders') / 8192")
    cut = f"({int(pages * 0.9)},0)"
    new = await c.fetch(f"SELECT id FROM orders WHERE ctid >= '{cut}'::tid ORDER BY random() LIMIT {int(lookups * 0.9)}")
    old = await c.fetch(f"SELECT id FROM orders TABLESAMPLE SYSTEM (1) WHERE ctid < '{cut}'::tid LIMIT {lookups // 10}")
    ids = [r["id"] for r in new + old]
    random.Random(seed).shuffle(ids)
    before = await stats(c)
    pool = await asyncpg.create_pool(DSN, min_size=clients, max_size=clients)
    chunks = [ids[i::clients] for i in range(clients)]

    async def worker(chunk):
        async with pool.acquire() as cc:
            for i in chunk:
                assert await cc.fetchval("SELECT amount FROM orders WHERE id = $1", i) is not None

    t0 = time.perf_counter()
    await asyncio.gather(*(worker(ch) for ch in chunks))
    wall = time.perf_counter() - t0
    await pool.close()
    after = await stats(c)
    return {"lookups": len(ids), "seconds": round(wall, 2), "lookups_per_s": round(len(ids) / wall, 1),
            "idx_blks_read": after["idx_read"] - before["idx_read"], "idx_blks_hit": after["idx_hit"] - before["idx_hit"]}


async def s4_wal_sample(c, rows=200_000):
    """Exact WAL breakdown (pg_walinspect) for 200k more rows at the final size; runs last, after every timed scenario.
    200k rows stays under max_wal_size, so the range is not recycled before it is read."""
    await c.execute("CREATE EXTENSION IF NOT EXISTS pg_walinspect")
    # keep the sampled WAL until it is read (v4 writes ~2.5 KB/row, so a checkpoint would recycle it); after all timed work
    await c.execute("ALTER SYSTEM SET wal_keep_size = '4GB'")
    await c.execute("SELECT pg_reload_conf()")
    lsn0 = await c.fetchval("SELECT pg_current_wal_insert_lsn()")
    for _ in range(rows // BATCH):
        await c.execute(BATCH_SQL, BATCH)
    lsn1 = await c.fetchval("SELECT pg_current_wal_insert_lsn()")
    r = await c.fetchrow("SELECT sum(count)::bigint AS records, sum(record_size)::bigint AS record_bytes, "
                         "sum(fpi_size)::bigint AS fpi_bytes, sum(combined_size)::bigint AS total_bytes, "
                         "(SELECT count(*) FROM pg_get_wal_records_info($1, $2) WHERE fpi_length > 0) AS records_with_fpi "
                         "FROM pg_get_wal_stats($1, $2)", lsn0, lsn1)
    await c.execute("ALTER SYSTEM RESET wal_keep_size")
    await c.execute("SELECT pg_reload_conf()")
    d = dict(r)
    d.update(rows=rows, fpi_share=round(d["fpi_bytes"] / d["total_bytes"], 4), wal_bytes_per_row=round(d["total_bytes"] / rows, 1))
    return d


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=KEYS, required=True)
    ap.add_argument("--rep", type=int, required=True)
    ap.add_argument("--rows", type=int, default=20_000_000)
    ap.add_argument("--only", choices=["s1"])
    a = ap.parse_args()
    out = {"variant": a.variant, "rep": a.rep, "rows": a.rows, "started": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    swap0 = swapouts()
    if a.only != "s1":
        c = await restart_and_reset(a.variant)
        await c.close()
        out["s2a_fresh"] = await s2()
        print("s2a", json.dumps(out["s2a_fresh"]), flush=True)
    c = await restart_and_reset(a.variant)
    out["versions"] = {"server": await c.fetchval("SHOW server_version"), "image": IMAGE, "asyncpg": asyncpg.__version__,
                       "shared_buffers": await c.fetchval("SHOW shared_buffers"), "max_wal_size": await c.fetchval("SHOW max_wal_size"),
                       "machine": platform.machine(), "macos": platform.mac_ver()[0],
                       "docker_vm_mem_bytes": int(sh("docker", "info", "--format", "{{.MemTotal}}").strip())}
    t0 = time.perf_counter()
    out["s1"] = await s1(c, a.rows)
    out["s1_total_seconds"] = round(time.perf_counter() - t0, 1)
    if a.only != "s1":
        out["s2b_big"] = await s2()
        print("s2b", json.dumps(out["s2b_big"]), flush=True)
        out["s3"] = await s3(c)
        print("s3", json.dumps(out["s3"]), flush=True)
        try:  # an error here must not throw away the timed scenarios above
            out["s4_wal_sample"] = await s4_wal_sample(c)
        except Exception as e:
            out["s4_wal_sample"] = {"error": f"{type(e).__name__}: {e}"[:300]}
        print("s4", json.dumps(out["s4_wal_sample"]), flush=True)
    await c.close()
    out["host_swapouts_delta"] = swapouts() - swap0
    print("host swapouts delta", out["host_swapouts_delta"], flush=True)
    name = f"{a.variant}_r{a.rep}" + ("_s1only" if a.only else "") + ("" if a.rows == 20_000_000 else f"_{a.rows}")
    (HERE / "results" / f"{name}.json").write_text(json.dumps(out, indent=1))
    print("wrote", name)


if __name__ == "__main__":
    asyncio.run(main())
