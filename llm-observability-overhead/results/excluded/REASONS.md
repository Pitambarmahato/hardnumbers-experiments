# Excluded runs
- phoenix-default pause r0 (2026-12-13 20:46): the unpause was scheduled on the asyncio event loop that the
  synchronous exporter blocks, so the backend stayed paused longer than 60 s. Harness fixed (wall-clock thread); re-run.
- phoenix-default outage r0 (2026-12-13 20:52, and again 2026-12-14 08:16): first hung through a host sleep, second hit the
  same harness flaw (restart never fired while the loop was blocked). No result written either time; re-run.
