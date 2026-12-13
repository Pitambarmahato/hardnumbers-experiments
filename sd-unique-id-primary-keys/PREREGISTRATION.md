### Pre-registered design (LOCKED 2026-12-12 by the user, before any code or run)

Minimal app: one table `orders(id <key>, created_at timestamptz, user_id int, amount numeric(10,2), note text)`,
~100-byte rows, Postgres 18 (official Docker image, pinned), **default `shared_buffers` (128 MB)**, other settings default.

| Variant | Key | Role |
|---|---|---|
| `uuidv4` | `uuid DEFAULT gen_random_uuid()` | naive (what most tutorials show) |
| `uuidv7` | `uuid DEFAULT uuidv7()` | designed |
| `bigint` | `bigint GENERATED ALWAYS AS IDENTITY` | baseline |
| `snowflake` | `bigint`, generated in the client (41-bit ms, 10-bit worker, 12-bit sequence) | book's design |

| Scenario | What we measure |
|---|---|
| S1 growth curve: 1 client, 1,000-row transactions, 0 to 20M rows (size set by the probe) | rows/s per 1M-row step, PK index size, WAL bytes/row and full-page images (`pg_stat_wal`), buffer hit ratio |
| S2 concurrency: 32 clients, single-row autocommit INSERTs, 60 s, on a fresh table and on the S1 table | inserts/s, p50/p99 latency |
| S3 reads: 100k point lookups by id, 90% on the newest 10% of rows | lookups/s, buffer hit ratio |

3 repeats each. Throughput order interleaved across variants per repeat.

Expected (common belief): v7 and bigint are always much faster than v4.

Hypotheses (locked 2026-12-12):
- **H1 (no early cost):** while the v4 PK index fits in `shared_buffers`, v4 insert throughput is within 20% of v7.
- **H2 (the cliff):** once the v4 PK index is 4x `shared_buffers` or more, v4 throughput is at most half of v7's.
- **H3 (WAL):** at the final size, v4 writes at least 3x the WAL per row of v7, mostly full-page images.
- **H4 (index size):** v4's final PK index is at least 30% larger than v7's.
- **H5 (v7 close to bigint):** v7 throughput within 25% of bigint at every size; v7 index larger than bigint's by 30-60%.
- **H6 (designed still fails, contention):** with 32 concurrent single-row writers on a fresh table, v4 inserts/s is
  at least v7's (right-edge page contention erases v7's lead while everything is cached).
- **H7:** Snowflake bigint within 15% of identity bigint on S1 throughput.

Falsified (headline) if: H1 fails (v4 already 20%+ slower while cached) OR H2 fails (no 2x gap past 4x buffers).

Quick gate (probe): S1 to the point where the v4 index passes 4x `shared_buffers` for v4 and v7 only, 1 repeat.
Stop if run-to-run noise is above 10%, or if the time to 20M rows makes 3 repeats x 4 variants exceed ~6 h
(then shrink the final size and say so).

## Step 5: Title + slug + meta

Working title: "UUIDv7 vs UUIDv4 vs Bigint: Postgres 18 Primary Keys Tested" (59 chars). Final after results.

## Step 6: Decision

Yellow-green: crowded head term, but the curve, WAL and concurrency angles are open. Proceed to probe after lock.

## Not in this pilot

MySQL/InnoDB (clustered index, different story), ULID/KSUID, sharded multi-node ID generation, foreign-key joins on
UUID columns, UUID stored as text.

### Probe (2026-12-12, after lock; `experiments/sd-unique-id-primary-keys/results/*_s1only.json`, probe.log)

Postgres 18.7 (Docker, 2 CPUs, 2 GB, shared_buffers 128 MB, max_wal_size 1 GB), asyncpg 0.30.0. S1 only, v4 and v7, 2 repeats, 20M rows.
- Total S1 time: v4 330.5 / 385.8 s (16.7% apart); v7 99.4 / 99.6 s (0.2%).
- 1-3M rows (index < shared_buffers): v4 187k / 193k rows/s, v7 228k / 210k (v4 ~13% slower) -> H1 direction holds.
- 15-20M rows (v4 index 584-768 MB, 4.6-6x buffers): v4 40k / 34k rows/s (16.4% apart), v7 202k / 197k -> ~5.4x gap, H2 direction holds.
- WAL per row at 20M: v4 2,565 B (392k FPIs in the last 1M rows), v7 225 B.
- Gate: effect >> noise, machine fine, time fine (~22 min per full repeat of 4 variants). **Noise rule (10%) FAILED for v4's slow phase (16%)**, likely checkpoint timing. Reported to the user before the full run.
- 1M-row smoke (rep 99, all variants): v4 196k, v7 246k, bigint 322k, snowflake 262k rows/s; index 38.6 / 31.6 / 22.5 / 23.0 MB.

### Amendment A1 (2026-12-12, user decision, written BEFORE the full run)

Probe noise rule failed (v4 slow phase 16% apart vs the 10% rule); the effect (~5x) is far larger. Full run uses **5 repeats**
instead of 3, variant order rotated each repeat; the article reports v4's spread (min-max) next to every v4 number.
Hypotheses and thresholds unchanged. Probe runs are not pooled into the full-run results.

### Machine incident (2026-12-12 21:14, during the full run)

First full run (v4 r0) stopped at 15M rows: host had 7% memory free and ~154k swap-outs per 10 s (Docker VM grows toward its
8 GB as the guest page cache fills, plus Brave/Chrome/VS Code/Teams). v4 step at 15M ran 13k rows/s vs ~40k in the probe.
No result file was written. Host swap during the probe was not recorded, so v4's 16% probe noise may be partly swap.
Fix: run.py now records the host swap-out delta per run; analyze.py excludes any run above 10,000 pages (~160 MB) and that
run is repeated. Full run restarts only with heavy apps closed.

### Amendment A2 (2026-12-12 ~21:45, during the full run, BEFORE any hypothesis is judged)

1. **FPI share (H3 "mostly full-page images"):** pg_stat_wal in PG 18 has no FPI byte count; the count x 8 KB estimate gave
   121% (impossible: FPIs omit the page hole). From repeat 1 on, each run ends with S4: 200k more rows at the final size,
   exact `pg_walinspect.pg_get_wal_stats` breakdown. Runs last, so no timed number changes. H3's FPI part is judged on
   runs that have S4 (repeat 0 does not). `CREATE EXTENSION pg_walinspect` was run once by hand during the uuidv7 r1 run.
2. **Swap guard:** repeat 0 runs swapped 33,766 (v4) and 23,075 (v7) host pages, above the 10,000 limit, yet both were
   faster than the probe (277 s vs 330-386 s; 82.5 s vs 99.4 s); bigint and snowflake swapped 0. Pending user decision
   after the run: raise the limit (and report per-run swap) or cap Docker at 4 GB and redo.
   **Resolved (21:47):** bigint r1 swapped 40,425 pages and ran 26% slower on S1 (88.2 vs 70.2 s) and 18% slower on S2b
   than bigint r0 (0 swap): swap does distort results. The 10,000-page rule stays as written; every run above it is
   re-run after the main pass (Teams, Brave and Chrome had been reopened). S4 works: bigint r1 FPI share 0.25%.

### Incident 2 (2026-12-12 22:01-22:35): disk stall in snowflake r2

S1 stopped at 7M rows for ~33 min. Postgres log: one checkpoint took write=1970 s for 2,095 buffers (normally seconds).
Host did not sleep (caffeinate held it, pmset log); host swap 0 at that point; Docker disk image 30 GB used, host 78 GB free.
Cause unknown (Docker VM disk I/O stall). **snowflake r2 is invalid and is re-run**, kept in results/excluded/ with this
reason. Re-run queue after the main pass: uuidv4 r0, uuidv7 r0, bigint r1 (swap) and snowflake r2 (stall).
**Correction (2026-12-13 10:05):** the host DID sleep. pmset log: 22:02:17 "Clamshell Sleep" on battery (lid closed);
only brief DarkWakes overnight; full wake 09:58. caffeinate cannot prevent clamshell sleep on battery. The stalled
checkpoint is the sleep, not a disk fault. Only snowflake r2 overlaps the sleep; it stays invalid and is re-run.
Rule for the rest of the run: Mac on AC power, lid open.

### Amendment A3 (2026-12-13 10:23, user decision, before any hypothesis is judged)

v4 r3 swapped 144,228 pages with Teams/Brave/Chrome open; 7 runs now excluded (results/excluded/REASONS.json). User chose to
cap the Docker Desktop VM at 4 GB (was 8 GB) instead of closing apps. Postgres limits are unchanged: the container's
2 GB cgroup cap includes its page cache, so the VM size bounds only host memory use. From now on each run records
`docker_vm_mem_bytes`. Consistency check before analysis: bigint and snowflake S1 totals under 4 GB must fall inside the
8 GB runs' range +-10%; if not, report it and ask before pooling. 9 valid runs kept (all under the 8 GB VM).

### Amendment A4 (2026-12-13 ~11:05, user decision, before any hypothesis is judged)

The swap rule from A2 is replaced. Evidence: with the Docker VM capped (A3), bigint r1 still swapped 41,241 pages, and
swapped runs show no slowdown: bigint 78.6 s (swapped) vs 70.2 / 78.1 / 87.5 s (clean); uuidv4 270.9 / 277.0 s (swapped)
vs 322.9 s (clean). My earlier note that swap made bigint r1 "26% slower" was wrong: clean bigint runs already span 25%.
New rule: keep every completed run except sleep-affected ones (results/excluded/, REASONS.json); a re-run replaces the run
it redoes. analysis.json lists each run's swap and VM size, and re-judges every hypothesis without runs above 10,000
swapped pages; any verdict that flips is reported in the article. Sleep-affected runs stay excluded.

### Outcome (2026-12-13 11:35; `experiments/sd-unique-id-primary-keys/analysis.json`, `tables.md`)

20 runs (5 per key), 7 superseded/excluded runs in results/excluded/. A3 check passed (bigint, snowflake 4 GB-VM S1 totals
inside the 8 GB runs' range +-10%). Medians across 5 repeats:
- **H1 REFUTED:** while the v4 index fits shared_buffers (1-3M rows), v4 ran at 0.75x of v7 (190,694 vs 253,635 rows/s), not within 20%.
  **Headline falsified:** random UUIDs already cost ~25% before the index outgrows memory.
- **H2 held:** past 4x shared_buffers v4 ran at 0.21x of v7 (45,825 vs 218,150 rows/s). S1 total 303 s vs 87 s.
- **H3 held:** v4 WAL 9.9x v7 per row (2,316 vs 234 B, 16-20M); S4 exact FPI share 92% for v4 (n=4), 0.1% for v7.
- **H4 refuted (narrowly):** v4 final index 1.295x v7 (779 vs 602 MB); threshold was 1.30.
- **H5 held:** v7 never below 0.79x of bigint at any 1M step; v7 index 1.40x bigint (602 vs 428 MB).
- **H6 refuted:** 32 writers on a fresh table: v4 0.97x v7 (18,717 vs 19,241 inserts/s). v7's lead nearly vanishes (3%) but v4 did not match it.
- **H7 uncertain:** snowflake/bigint S1 throughput 0.876 (held) with all runs, 0.838 (refuted) without the swapped bigint run (A4 sensitivity flip). Report both.
- Other: on the 20M table, 32 writers: v4 11,481 vs v7 17,679 inserts/s. Point lookups (90% newest rows): v4 16,508 vs v7 19,836 /s.
- Open before drafting: snowflake S1 WAL/row 447 B (16-20M median) vs 217 B in its S4 sample; explain or report as unexplained.
- **Snowflake WAL explained (2026-12-13):** 3 of 5 snowflake runs have one 1M-row step with ~150k FPIs (1,400-1,490 B/row);
  all other steps match bigint (~170-260 B/row). Postgres log: autovacuum of `orders` wrote 96k-172k FPIs (0.8-1.4 GB WAL)
  per pass; data_checksums=on (PG 18 initdb default) so the first vacuum pass WAL-logs page images. When that pass lands
  inside S1 depends on timing, not on the key. The S4 sample (no vacuum) is the clean WAL-per-row comparison.
