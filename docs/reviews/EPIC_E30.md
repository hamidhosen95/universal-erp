# EPIC E30 — Writers: what a posting costs when somebody else is posting too

**Status: delivered.** Decision: `ADR-0039-the-ledger-serialises-postings.md`. Instrument: `tools/load_writers.sh`
(`backend/tools/load_writers.py`); reading: `evidence/platform/load_writers.txt`. **Files D-107 and D-108; closes
nothing.** Branch `arena/dca35155-universal-erp`, cut from `b82fff9` (the E29 merge).

## 1. Why this epic existed

Every performance number this programme had produced before today came from **one connection**. E28's *"a posting
costs 10 ms"* and E29's *"a trial balance costs 3 ms"* were true and were measurements of a ledger taking turns with
itself. `ARCHITECTURE.md` §13 has carried *"≥ 200 vouchers/s sustained; p95 posting latency < 120 ms"* since E01, and no
run had ever been performed.

Two design decisions made this worth measuring rather than assuming:

* **ADR-0009 requires gapless numbering**, implemented as one row per tenant that every posting updates — a lock held
  to commit;
* **E29 added a projection** maintained inside the posting transaction, whose rows are shared by every posting on the
  same account and day.

## 2. What was built

`backend/tools/load_writers.py` — postings through the real service (`fin.post_entry`: guards, RLS, projection
triggers, the permission path) from N threads at once, plus three controls and an integrity check. `tools/
run_write_checks.sh` runs it and writes `evidence/platform/load_writers.txt`.

Three gate tests (`tests/integration/test_concurrent_postings.py`, 1.7 s) hold the properties a latency table cannot:

| test | what it protects |
|---|---|
| `test_concurrent_postings_lose_nothing_and_double_nothing` | 4 writers × 10 postings: every id returned once, entry numbers unique and **gapless**, and the money adds up in Decimal |
| `test_the_projection_survives_concurrent_writers` | 6 writers hammering the same two rollup rows: the verifier is silent afterwards, 2 projected rows |
| `test_the_counter_serialises_one_tenant_and_not_another` | hold the counter 400 ms: the same tenant's posting waits, another tenant's does not |

## 3. The reading — 2 vCPU, 3 GB, one local PostgreSQL 16.2

| writers | postings/s | per writer | p50 | p95 | failed |
|---:|---:|---:|---:|---:|---:|
| 1 | 117 | 117 | 8 ms | 10 ms | 0 |
| 2 | 155 | 78 | 12 ms | 16 ms | 0 |
| 4 | 157 | 39 | 19 ms | 54 ms | 0 |
| 8 | 160 | 20 | 42 ms | 104 ms | 0 |

**The shape is a queue**: throughput flat at ~160/s, per-writer latency rising linearly. Not a slow query — a serial
critical section.

Three controls:

| control | reading | rules out |
|---|---|---|
| four tenants, the same 16 writers | ~199/s, **1.2×** | that the ceiling is per tenant — at 2 vCPU the machine saturates first |
| `synchronous_commit = off` | 139/s (1 writer), 178/s (8) | that commit durability is the bottleneck |
| same accounts vs. eight different pairs | 170/s vs 167/s | that E29's projection rows contend — they inherit the counter's lock |

The mechanism, measured: hold the tenant's sequence row for 1,500 ms → a posting into that tenant returns at **1,516 ms**,
a posting into a different tenant at the same instant at **26 ms**.

And afterwards: **10,302 entries, no gaps, zero projection drift, balanced ledger, zero failures** across every run —
including 8 writers on one projection row. No deadlocks, no serialisation errors, nothing lost.

## 4. What it means

- **The target is not met, and it never was measured.** On 2 vCPU a tenant posts ~160/s with p95 104 ms at 8 writers.
  The architecture's ≥ 200/s is now an honest "unverified at production size" (**D-107**) rather than a claim with no
  run behind it. *(D-107 was closed in E39/ADR-0048: at 300,849 entries the deployed two-writer shape sustains 226
  postings/s, p50 8.50 ms, p95 11.19 ms — the CPU, not the counter, is the ceiling at this size.)* The ADR does not move the target to fit the box — a target that follows the measurement measures
  nothing.
- **Nothing is optimised.** 160/s is 576,000 entries an hour; the pilot profile posts tens. Pooling pre-allocated
  numbers would trade gaplessness — an audit requirement — for throughput nobody needs. The three options (gapless,
  pooled, per-document-type numbering) are on the record as an **owner decision** for the day a tenant needs more.
- **The pool is the other ceiling** (**D-108**): the instrument ran through the application's real engine at its
  default **5 + 5** connections — what a deployment gets out of the box — so beyond ten concurrent postings the queue
  is the pool, and nobody chose that number for this workload.
- **Concurrency is safe**, which is the epic's other half and the one that mattered more: the projection E29 added was
  not designed for contention and did not need to be.

## 5. What the gate says

```text
pytest tests/integration/test_concurrent_postings.py   →  3 passed in 1.7 s
bash tools/run_platform_checks.sh                      →  RESULT: PASS — all platform checks green
tools/run_write_checks.sh                              →  RESULT: PASS -> evidence/platform/load_writers.txt
pytest tests/ tests/ (PostgreSQL 16.2)                 →  1203 passed (was 1200)
```

## 6. What this epic did not do

- It did not measure **read** concurrency: E28's and E29's instruments are single-writer too, so a trial balance under
  thirty simultaneous readers is still unmeasured.
- It did not measure the **approval kernel** under contention, connection-pool behaviour under HTTP load, or the
  job runner's interaction with postings.
- It did not run on production-sized hardware: 2 vCPU is the smallest reasonable target and the most pessimistic, and
  the 1.2× four-tenant control says the box saturates before the ledger does — which is the honest limit of what this
  instrument can conclude.
