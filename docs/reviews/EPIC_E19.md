# EPIC E19 — Two writers, one ledger

**Delivered 18 November 2026.** Gate: `EPIC_E19_CONCURRENCY_PLAN.md` (status: delivered). Decision record:
**ADR-0028**. Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md` §25. Evidence:
`evidence/finance/integration_concurrency.txt`.

## What the epic is

Every proof the product had — six walks, a boundary, a deliverable — ran **sequentially**, and the evidence
pack said so in writing since E04: *"no load or multi-writer contention test has been executed."* Three
concurrency mechanisms had never been raced: the transactional entry sequence, the advisory lock behind the
period-overlap trigger, and the row locks the close never took.

E19 raced all three. Two held. The third was **missing**, and that is the epic.

## D-86 — the close's verdict did not describe what it froze

Found before any test was written, by a probe that used an event inside the checklist to open the window that
has always existed between "decide" and "lock":

```
thread A   run_close(2026-01)   PERIOD_OPEN ✓  NO_DRAFT_ENTRIES ✓  …  all passing   ← a read
thread B          post_entry(2026-01-31, 250)  → committed                          ← a write
thread A   … locks the period   →  CLOSED
entries in the closed period: [(1, 'before'), (2, 'landed during the close')]
```

The posting was **neither seen by the checklist nor refused by the lock**. It landed inside a closed period,
and the run recorded "no drafts, balanced, reconciled" about a period that no longer matched the verdict it
froze. The auditor's question — *are the figures that were reviewed the figures that were locked?* — had no
answer, because the product had never made it true. Every sequential test passes with this defect present;
the window only exists when two writers overlap.

**Fix** (no schema, two rows that already existed):

| Where | Lock | Why |
|---|---|---|
| `reporting.run_close`, `service.close_period` | `SELECT … FOR UPDATE` on the period row **before the first step** | the close waits for in-flight postings, then checks the period it is about to freeze |
| `service._find_period` (every posting, including a closing transfer) | `SELECT … FOR SHARE` on the same row | postings stay concurrent with each other and exclude only the close |

Lock order is one-way — period row, then the entry sequence — so the pair cannot deadlock. The race now has
**two outcomes instead of three**: a posting is either inside the period *and seen by the checklist*, or
**refused** with `FIN-PERIOD-CLOSED`.

## D-87 — the checklist's order was sorted on a constant

The full suite failed once, on a step-order assertion that had been passing for several epics. Cause:
`fin.close_step.checked_at` carries `now()`, which in PostgreSQL is the **transaction's** start time, so every
step of a run shares one value and `ORDER BY checked_at` sorted a constant — the run came back in whatever
order the plan produced. The order is the argument a checklist makes (`PERIOD_OPEN` first,
`RESULT_TRANSFERRED` last) and `run_close` already asserted it before writing; the read path now sorts by the
declared `CLOSE_STEPS`. The test was **not weakened** — it was correct, and it was the *product* that was not
deterministic.

## What held, and is now recorded as held

| Mechanism | Race | Outcome |
|---|---|---|
| `fin.entry_sequence` (ADR-0009) | 4 writers × 10 postings on a barrier | numbers **1…40**, distinct, gapless, balanced, trial balance 400 a side |
| `fin.assert_period_no_overlap` | 4 writers declaring one month at once | one `OK`, three `FIN-PERIOD-OVERLAP`, one period row |

## The proof

`backend/tests/integration/test_concurrency.py` — **8 tests**, real threads, one connection per writer, **no
sleeps**: a `threading.Barrier` starts the writers and an event inside the checklist decides the interleaving.

| Test | Asserts |
|---|---|
| `test_entry_numbers_are_unique_and_gapless_under_contention` | 40 entries, 1…40, no duplicate, no gap |
| `test_only_one_writer_can_declare_the_same_period` | one winner, three refusals, one row |
| `test_a_posting_cannot_land_between_the_checklist_and_the_lock` | the D-86 regression: poster **refused**, period holds only what the checklist saw |
| `test_the_close_waits_for_a_posting_that_is_already_in_flight` | the other half of the dichotomy: the entry lands and the run sees it |
| `test_a_posting_blocks_while_the_period_row_is_held` | the lock is load-bearing: a 700 ms `statement_timeout` cancels a waiting `_find_period`, which then succeeds once released |
| `test_two_writers_with_one_idempotency_key_post_one_entry` | one entry, at most one `CONFLICT` |
| `test_two_tenants_post_at_once_and_see_only_their_own` | per-tenant sequences, RLS holds under concurrent writes |
| `test_the_close_reports_its_steps_in_the_checklist_s_order` | D-87: the order is the declaration, and the column ties by construction |

Stability matters as much as the assertions for a concurrency proof: the file was run **three times in a row,
8/8 each time**, and the close-vs-post test is written as a dichotomy rather than a timing, precisely so that
it cannot flake.

## Gates

| Gate | Result |
|---|---|
| `tools/run_pg_integration_checks.sh` | **PASS** — 395 integration tests on PostgreSQL 16.2 as `app_rw`, new `integration_concurrency.txt` stage |
| `tools/run_platform_checks.sh` | **PASS** — all platform checks green (RLS harness assertions unchanged: no SQL changed) |
| `pytest` (everything) | **998 passed** in 153 s (was 990) |

No route, no permission, no error code, no migration and no SQL file changed. ADRs **28**.

## What this epic does not claim, in the epic's own words

A load or soak test — six threads prove a locking discipline, not a capacity plan. Connection-pool tuning
under sustained contention. A retry policy for a posting that blocks past `statement_timeout` (today the
request fails and the tenant retries). And the multi-process / read-replica question, which row locks alone do
not answer.

## Open, unchanged

**D-83** (AR reconciliation all-time), **D-60**, **D-61**, **D-73**, D-66's `/health/scheduler` half, email
transport unproven — and **E07-8 / `ORG-01`** (multi-company, carrying D-62), which needs an owner decision
rather than more code.
