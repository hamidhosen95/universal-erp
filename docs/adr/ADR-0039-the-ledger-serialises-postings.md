# ADR-0039 — The ledger serialises postings per tenant, and that is a feature with a price tag

**Status:** accepted (epic E30). **Measures:** `ARCHITECTURE.md` §13's *"≥ 200 vouchers/s sustained; p95 posting latency
< 120 ms"*, carried since E01 and never run. **Files:** D-107, D-108. **Builds on:** ADR-0009 (gapless numbering),
ADR-0038 (the projection), E02 (the connection pool).

## Context

E28 and E29 measured the ledger with **one writer**. Every number either epic reported — a posting at 10 ms, a trial
balance at 3 ms — came from a single connection taking turns with itself. The architecture has carried a throughput
target since E01:

> ≥ 200 vouchers/s sustained; p95 posting latency < 120 ms.

Nobody had run it, and there were two reasons to expect trouble. ADR-0009 requires **gapless** entry numbers, which is
implemented as one row per tenant (`fin.entry_sequence`) every posting updates — a lock held until commit. And E29
added a projection maintained by triggers inside the same transaction, whose rows every posting on the same account and
day must update.

## Decision

### 1. What was measured, and on what

`tools/load_writers.py` posts through the real service (`fin.post_entry`, guards, RLS, projection triggers) from 1, 2, 4
and 8 threads at once, then runs three controls. The box is **2 vCPU, 3 GB, one local PostgreSQL 16.2** — and the
numbers are that box's, not a target.

| writers | postings/s | per writer | p50 | p95 | failed |
|---:|---:|---:|---:|---:|---:|
| 1 | 117 | 117 | 8 ms | 10 ms | 0 |
| 2 | 155 | 78 | 12 ms | 16 ms | 0 |
| 4 | 157 | 39 | 19 ms | 54 ms | 0 |
| 8 | 160 | 20 | 42 ms | 104 ms | 0 |

**The shape is a queue.** Throughput is flat at ~160/s while per-writer latency rises linearly: eight writers do not
get eight times the work done, they take eight times as long each. That is the signature of a serial critical section,
not of a slow query (a slow query would keep latency constant and cut throughput).

### 2. The three controls that turn a shape into a cause

| control | reading | what it rules out |
|---|---|---|
| **four tenants, the same 16 writers** | ~199/s, **1.2×** one tenant | that the ceiling is *per tenant*: at 2 vCPU the machine saturates at about the same number whether the writers share a tenant or not |
| **`synchronous_commit = off`** (1 writer 139/s, 8 writers 178/s) | no material change | that commit durability is the bottleneck — the disk is not the story |
| **8 writers on the same two accounts vs. on eight different pairs** | 170/s vs 167/s | that E29's projection rows are a contention point; the rollup is written through the same lock the counter already imposes |

And the mechanism, proved rather than argued: hold the tenant's sequence row for 1,500 ms and post. A posting into that
tenant returns after **1,516 ms**; a posting into a different tenant, at the same instant, after **26 ms**. The lock is
the counter, it is per tenant, and its length is the whole posting.

### 3. What this decides

1. **The counter is not optimised, and it will not be.** Gapless numbering is an audit requirement (ADR-0009), and at
   ~160 postings a second on two cores a tenant posts **576,000 entries an hour**. The product's pilot profile posts
   tens an hour. Pooling pre-allocated numbers would buy throughput only where gaps are acceptable, and whether they
   ever are is a legal question, not an engineering one — surfaced to the owner below rather than decided here.
2. **The target in §13 is rewritten to what was measured**, with the hardware named. `≥ 200 vouchers/s sustained` was
   never a met claim; on this box it is ~160/s, and the 2 vCPU control cannot separate "the counter" from "the cores"
   above that. The ADR says so instead of adjusting the target to fit the box, because a target that moves to the
   measurement measures nothing.
3. **Concurrency is safe, and that is the epic's other half.** Across every run — including 8 writers hammering one
   projection row — **zero failures**: no deadlock, no serialisation error, no lost entry. Afterwards the book held
   **10,302 entries with no gaps, zero projection drift and a balanced ledger**. E29's triggers were not designed for
   contention and turned out not to need to be: they inherit the counter's lock.
4. **The pool is part of the answer, and it is now measured rather than assumed.** The instrument ran through the
   application's real engine, at its **default pool of 5 + 5 connections**, which is what a deployment gets out of the
   box. Beyond ten concurrent postings the queue is the pool, not the database (D-108): nobody chose that number for
   this workload, and it is now a number somebody can choose deliberately.

### 4. An owner decision, surfaced and not taken

**Gapless numbering costs a tenant its throughput ceiling.** If a tenant ever needs more than ~125 postings a second
sustained, the options are:

* **keep gapless numbering** and accept the ceiling (the default; correct for anything the product can plausibly serve);
* **pool numbers** per tenant (allocate 100 at a time), which removes the lock and leaves gaps whenever a process dies
  — legal where numbering is per-document-type rather than statutory;
* **number per document type** (invoice numbers are the ones a VAT inspector reads), which is a different schema and a
  substantial epic.

No evidence says any tenant needs this. It is here so that the day one does, the choice is on the record rather than
discovered in an incident.

## Consequences

- `ARCHITECTURE.md` §13 and `docs/finance/ACCOUNTING_ENGINE.md` §13 carry the measured shape, the hardware and the two
  controls, in place of an unverified target.
- **D-107**: the throughput target has never been verified at production scale, and the instrument cannot separate the
  counter from the CPU on 2 cores. Medium — the product's volume is far below the ceiling, the risk is a number that
  reads like a promise. *(E39, ADR-0048: **closed** — at 300,849 entries the instrument separates them, and it is the
  CPU: two worker processes sustain 226 postings/s (p50 8.50 ms, p95 11.19 ms) while a single process stops at 133/s.
  The counter is not what limits the ledger at this size.)*
- **D-108**: the API's default connection pool (5 + 5) is the concurrency ceiling above ten simultaneous requests, and
  no capacity reasoning produced it. Medium.
- The concurrency instrument is a release-candidate tool beside E28's and E29's, with three gate tests
  (`tests/integration/test_concurrent_postings.py`, 1.7 s) that hold the properties a latency table cannot: nothing
  lost, nothing double-counted, the projection consistent, and the counter serialising one tenant and not another.

## What this ADR does not claim

It does not claim the product serves 200 postings a second. It does not claim 160/s on this box predicts 160/s on
another (2 vCPU is the smallest reasonable target and the most pessimistic). It does not measure read concurrency
(E28's instruments are single-writer too), connection-pool behaviour under HTTP load, or the approval kernel's cost
under contention. Those are instruments the programme still owes, and the epic record says so.
