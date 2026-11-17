# ADR-0028 — The close holds the period row, and a posting shares it

**Status:** accepted (epic E19). **Extends:** ADR-0004 (the immutable ledger), ADR-0009 (identifiers and
sequence integrity), ADR-0010 (release gates), ADR-0023 (the close reconciles both sides of the ledger).
**Supersedes:** nothing.

## Context

Every proof the product had — six walks, a boundary, a deliverable — ran **sequentially**, and the evidence
pack said so in writing since E04: *"no load or multi-writer contention test has been executed."* The engine
carried three concurrency mechanisms nobody had raced: a transactional entry sequence, an advisory lock behind
the period-overlap trigger, and the row locks the close never took.

Two of the three came out sound. Four writers posting ten entries each produced numbers 1…40, distinct and
gapless; four writers declaring the same month at the same instant produced one period and three
`FIN-PERIOD-OVERLAP` refusals. The third was missing:

```
thread A   run_close(2026-01)   PERIOD_OPEN ✓  NO_DRAFT_ENTRIES ✓  …  all passing   ← a read
thread B          post_entry(2026-01-31, 250)  → committed                          ← a write
thread A   … locks the period   →  CLOSED
entries in the closed period: [(1, 'before'), (2, 'landed during the close')]
```

`run_close` **read** the period, decided, and then **wrote** to it, with no lock in between. A posting that
committed inside that window was neither seen by the checklist nor refused by the lock; the run recorded "no
drafts, balanced, reconciled" about a period that no longer matched the verdict it froze. That is defect
**D-86**, and it is invisible in every sequential test because the window only exists when two writers overlap.

The question the close exists to answer — *are the figures that were reviewed the figures that were locked?* —
had no answer, because the product never made it true.

## Decision

### 1. The period row is the serialisation point

It is the object the close freezes and the object a posting must join. A ledger-wide lock would serialise
tenants that share nothing; a per-entry lock would serialise nothing that matters. The row that decides
"which period owns this date" is the row both paths must agree about.

### 2. `FOR UPDATE` in the close, taken **before** the first step

`run_close` and `close_period` take `SELECT … FOR UPDATE` on the period row at the top of their transaction:

- a posting already in flight blocks the close until it commits, so **the checklist reads the period as it
  will lock it**;
- a posting that arrives afterwards blocks, then re-reads the status and is refused with
  `FIN-PERIOD-CLOSED` — the same answer it would get a second later.

A checklist that takes its lock at the end is a checklist whose verdict describes the past. That is the whole
of the rule.

### 3. `FOR SHARE` on the posting path

`service._find_period` — the one place every posting resolves its period, including a closing transfer
(ADR-0026) — reads the row `FOR SHARE`:

- two postings hold it **shared** and never block each other, so nothing is serialised that should not be;
- a posting and a close are **mutually exclusive**, which is exactly the pair that was broken.

Lock order is one-way: the period row first, then the entry sequence row. Two transactions that both respect
that order cannot deadlock, and the suite exercises the pair concurrently to keep that true.

### 4. The race has two outcomes, not three

| Outcome | When |
|---|---|
| the posting is inside the period **and the checklist saw it** | the posting committed before the close acquired the row |
| the posting is **refused** (`FIN-PERIOD-CLOSED`) | the close held the row when the posting asked |

There is no state where an entry lands inside a period after the verdict that closed it. The test asserts the
dichotomy rather than a timing, which is why it does not flake.

### 5. The order of a close run is read from the declaration, not from a clock

Found in the same epic (**D-87**): `fin.close_step.checked_at` carries `now()`, which in PostgreSQL is the
**transaction's** start time — every step of a run has the same value, so `ORDER BY checked_at` sorted a
constant and a run came back in whatever order the plan produced. The order of a checklist is part of what a
checklist *is* (`PERIOD_OPEN` first, `RESULT_TRANSFERRED` last), and `run_close` already asserts that order
before writing; the read path now sorts by the declared `CLOSE_STEPS`, with an unknown code last so a future
step cannot be silently mis-placed.

No schema change: the column is a fine record of *when* the run happened, and a poor carrier of *in what
order*.

## Consequences

- **The close's verdict now describes what it froze.** The blocking discipline is a row lock on a table that
  already existed; there is no new table, column or index, and no migration.
- **Postings stay concurrent with each other.** The exclusion is against the close only, so the ordinary load
  path is untouched — which the numbering test still proves at four writers.
- **A close can be slower under load, by design**: it waits for in-flight postings rather than locking around
  them. That is the trade the checklist asks for.
- **Two latent flaky tests became deterministic.** The step-order assertion in `test_p2p_flow` had been
  passing by heap order; it failed the first time E19 changed the transaction's shape. Fixing the read path
  fixed the test, and a new assertion records *why* the column cannot carry the order.
- **Still open, named:** a load or soak test (a different instrument), connection-pool tuning under
  sustained contention, retry policy for a posting that blocks past `statement_timeout` (today: the request
  fails and the tenant retries), and the multi-process/read-replica question, which row locks alone do not
  answer.
