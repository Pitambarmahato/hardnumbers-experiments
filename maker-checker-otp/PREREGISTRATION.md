# Plan and pre-registered hypotheses

## Question
A payment approval flow (maker creates, checker approves with a one-time code, money moves). Which designs still hold when requests arrive in parallel?
Local toy service and fake money only. No real system is touched. **Not a reconstruction of any bank incident:** how the reported December 2026 incidents happened is unconfirmed.

## Designs (Python + Postgres 16)
| Name | What it does |
| --- | --- |
| `naive` | read, check in application code, then write (READ COMMITTED) |
| `guard` | `naive` plus `UPDATE ... WHERE status='pending'` on approval |
| `serializable` | `naive` code at SERIALIZABLE, no retry |
| `hardened` | conditional updates for status, OTP use, attempt counter and daily limit; OTP bound to request id and amount; unique ledger row per request |

## Tests (100 trials each, 3 rounds)
- **T1 double approve:** 50 parallel approvals of one pending transfer. Count: times money moved.
- **T2 OTP guessing:** 200 parallel wrong codes, lockout at 5 attempts. Count: codes actually compared.
- **T3 daily limit:** 50 parallel transfers of 100 against a limit of 500 (stolen API credential case). Count: money moved.
- **T4 edit during approval:** maker edits the amount while the checker approves. Count: trials where moved amount differs from the amount the checker was shown.
- **T5 honest traffic:** distinct transfers, no attack, 50 workers. Count: approvals/s and error rate.

## Pre-registered hypotheses (LOCKED 2026-12-27 by the user, before any data; never edit after the run)
The expected answer: "maker-checker plus OTP is secure; a status check prevents double approval."
- **H1:** `naive` moves money more than once in >= 90% of T1 trials. Falsified if < 50%.
- **H2:** in T2, `naive` compares >= 25 codes despite the limit of 5 (median). Falsified if <= 10.
- **H3:** in T3, `naive` and `guard` move >= 2x the daily limit (median). Falsified if either is < 1.5x.
- **H4:** `guard` has 0 double executions in T1 but moves an unapproved amount in >= 1 T4 trial. Falsified if it double-executes, or T4 is 0.
- **H5:** `serializable` breaks no limit in T1-T3, but > 20% of honest T5 approvals fail with serialization errors. Falsified if a limit breaks, or errors < 5%.
- **H6:** `hardened` has 0 violations in T1-T4 and at most 20% lower T5 throughput than `naive`. Falsified if any violation, or throughput drop > 35%.

## Rules
Record every trial row; `analyze.py` produces all tables; hypotheses are never edited after the lock (dated amendments only). Stop on battery or swap growth > 1 GB.
