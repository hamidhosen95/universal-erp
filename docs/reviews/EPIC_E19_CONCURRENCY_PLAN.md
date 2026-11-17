# EPIC E19 — Two writers, one ledger: the close must hold the lock it applies

**Status: delivered** — see `EPIC_E19.md` for what shipped, ADR-0028 for the decision, and
`evidence/finance/integration_concurrency.txt` for the raw proof. This document is kept as the gate as it was
approved; §1 is the finding as the probe produced it, before the fix.

**What this epic is.** Every proof so far — six walks, a boundary, a deliverable — ran **sequentially**, and
the evidence pack has said so in writing since E04: *"no load or multi-writer contention test has been
executed."* Meanwhile the engine carries three concurrency mechanisms nobody has ever raced: a transactional
entry sequence, an advisory lock behind the period-overlap trigger, and row locks the close never takes.

This epic races them, and found the third one missing.

## 1. The finding, before the walk

```
thread A   run_close(2026-01)      PERIOD_OPEN ✓  NO_DRAFT_ENTRIES ✓  … ALL PASSED
thread B          post_entry(dated 2026-01-31, 250)   → committed
thread A   …  locks the period   →  status CLOSED
```

Result on the book as E19 found it:

```
close status: CLOSED
period status: CLOSED
entries in the closed period: [(1, 'before'), (2, 'landed during the close')]
```

The close's verdict was taken over a **read** and applied as a **write**, with no row lock in between. A
posting that committed while the checklist ran was neither seen by the checklist nor refused by the lock: it
landed inside a period that is now closed, and the run recorded `NO_DRAFT_ENTRIES`, `LEDGER_BALANCED` and the
rest as if nothing had happened. The auditor's question — *"are the figures that were reviewed the figures
that were locked?"* — has no answer, because the product never made it true.

That is **D-86**. It is not a lost update and it is not corruption; it is **a verdict that does not describe
what it froze**, and it is invisible in every sequential test.

The other two mechanisms came out of the same probe **sound**, which is worth recording as much as the
defect: 4 writers × 10 postings produced entries 1…40, distinct and gapless; and four writers declaring the
same window at the same instant produced exactly one period and three `FIN-PERIOD-OVERLAP` refusals.

## 2. The fix: the close holds the row, and the posting path respects it

Two row-lock disciplines, both of which are **reads the product already made**, changed to take the lock they
were missing:

| Where | Lock | Effect |
|---|---|---|
| `_find_period` (every posting, including a closing transfer) | `SELECT … FOR SHARE` on the period row | a posting that arrives while a close holds the row **waits**, then re-reads the status and is refused with `FIN-PERIOD-CLOSED` |
| `run_close`, `close_period` | `SELECT … FOR UPDATE` on the period row, **before the first step** | the close waits for in-flight postings, then runs the checklist over a period nobody can be writing |

`FOR SHARE` is shared, so two postings do not block each other — the only exclusion is against the close
itself, which is exactly the serialisation the checklist needs. Lock order is one-way (period row, then the
entry sequence), so the pair cannot deadlock.

The result is a **two-state** race instead of a three-state one: a posting is either **fully before** the
checklist (and the checklist sees it) or **refused**. There is no third state, and the assertion in §3 is
written as that dichotomy.

## 3. What the proof must show

| Property | How it is asserted |
|---|---|
| entry numbers are unique and gapless under contention | 4 writers × 10 postings → 40 rows, numbers 1…40, every entry balanced, trial-balance debit total 400 |
| one window, one period | 4 writers declaring the same month simultaneously → exactly one `OK`, three `FIN-PERIOD-OVERLAP` |
| **a posting cannot land between the checklist and the lock** | the probe of §1, re-run: the poster is **refused** (`FIN-PERIOD-CLOSED`) and the period contains only what the checklist saw |
| the lock is load-bearing | one session holds `SELECT … FOR UPDATE` on the period; a second session's `post_entry` under a short `statement_timeout` **times out** rather than posting; released, it succeeds |
| idempotency survives a race | two writers, one `idempotency_key` → exactly one entry, at most one `CONFLICT` |
| two tenants do not see each other | two tenants posting concurrently → each sees only its own entries, and each numbers from 1 |

## 4. Where the proof lives

- `backend/tests/integration/test_concurrency.py` — the table in §3, with real threads and real connections
  (no sleeps: `threading.Barrier` and events decide the interleaving).
- `evidence/finance/integration_concurrency.txt` — raw output from `tools/run_pg_integration_checks.sh`.
- `docs/reviews/EPIC_E19.md` and ADR-0028.

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E19-1** | Where the serialisation point is | The **period row**. It is the object the close freezes and the object a posting must join; a ledger-wide lock would serialise tenants that share nothing. |
| **E19-2** | Shared or exclusive on the posting path | **Shared** (`FOR SHARE`): postings stay concurrent with each other, and exclude only the close. |
| **E19-3** | Timing of the close's lock | **Before the first step.** A checklist that locks at the end is a checklist whose verdict describes the past. |
| **E19-4** | What a refused posting says | `FIN-PERIOD-CLOSED`, unchanged. A tenant sees the same answer as a posting that arrives a second later, because under the lock it *is* the same answer. |
| **E19-5** | Scope | `service._find_period`, `service.close_period`, `reporting.run_close`. **No schema**: the locks are row locks on a table that already has the rows. |
| **E19-6** | What is not claimed | No throughput numbers and no load test. Six threads prove a locking discipline, not a capacity plan; the epic says which of the two it is proving. |

## 6. Non-goals, named

A load or soak test (a different instrument, and a different epic), connection-pool tuning, a distributed lock
for multi-process deployments (the locks are PostgreSQL row locks; a future read-replica design would need its
own answer), and retry/backoff policy for a blocked posting — the driver's statement timeout is the current
answer and stays.
