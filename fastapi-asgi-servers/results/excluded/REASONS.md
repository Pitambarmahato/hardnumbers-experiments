# Excluded rows

`capacity_before_A3.jsonl`: 9 capacity cells (round 1 + first of round 2) run with k6 `preAllocatedVUs: 200`. Steps failed on '>= 1% dropped iterations' while app and k6 CPU were low (e.g. Granian /io 4,000 req/s: app 63%, k6 48%, 1.03% dropped): k6 had to add VUs mid-step. Fixed in amendment A3 (pre-allocate ceil(rate x 0.1) + 200 VUs). Deploy, rolling and memory rows from round 1 are unaffected and kept.

`capacity_A3_variable_connections.jsonl`: 4 capacity cells (round 1) run under A3, where k6 pre-allocated ceil(rate x 0.1) + 200 VUs, so connection count grew with the rate (about 1,200 connections at 10,000 req/s). Capacity then measured rate plus connection count; Granian collapsed above about 1,024 connections (its default backpressure, unconfirmed as the cause). Replaced by amendment A4 (fixed 1,000-connection pool).
