# EPIC E21 — The lock's second door

**Delivered 18 November 2026.** Gate: `EPIC_E21_LOCK_SECOND_DOOR_PLAN.md` (status: delivered). Decision record:
**ADR-0030** (amending ADR-0026). Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md` §27. Evidence:
`evidence/finance/integration_locked_reversal.txt`, `evidence/finance/migration_0016.txt`,
`evidence/finance/ledger_invariants.txt`, `evidence/finance/ledger_negative_controls.txt`.

## What the epic is

E17 opened the period lock exactly one door — the transfer of a result — and wrote the rule down. E20, proving a
date default, found the door the lock should have had and didn't: **after a close, no entry in that month could
ever be marked reversed** (D-89). E21 opens that door, narrowly, and makes the mark prove itself.

## D-89 — the correction nobody could record

```
fin.reverse_entry(original in January, dated 2026-02-01)
  → inserts the reversal in February (open)                         ✓
  → posts it                                                        ✓
  → UPDATE January's entry SET status='REVERSED', reversed_by_id=…  ✗ FIN-PERIOD-CLOSED
```

Recording a reversal is an `UPDATE` of a row inside the closed month, and `fin.assert_period_open` refused every
row in a period that is not `OPEN`; its one door admitted only a `CLOSING` entry dated at the period end. A
tenant could post an adjusting entry but never link it, and the original said `POSTED` forever. Every month a
business closes — that is, every month it reports on — was uncorrectable through the product's own mechanism.

The fix was **indicated by the ledger itself** rather than invented: `fin.guard_entry_immutable`, the trigger
whose whole job is "a posted entry cannot be modified", *already* admitted exactly this transition. Two
triggers, one transition — the guard calling it *not an edit*, the lock calling it *a change*. The lock was
wrong in the way E17 had already ruled on once: **it stops the trading from changing, not the bookkeeping from
being recorded.**

## The fix

| Where | Change |
|---|---|
| `fin.assert_period_open` (`sql/102_lock_second_door.sql`) | a **second door**: an `UPDATE` is admitted inside a locked period when `POSTED → REVERSED` with `reversed_by_id` set and **every meaningful column identical** (tenant, number, date, period, currency, rate, description, source type/id, closing target, reversal target, idempotency key, correlation id, posting instant/actor, creation instant). `version` is not compared: a counter is not data |
| `fin.guard_entry_immutable` (same file) | the mark must be **evidenced**: `reversed_by_id` names a `POSTED` `REVERSAL`, in the same tenant, whose `reversal_of_id` points back at the entry — in every period, not just locked ones. Refusal is `FIN-ENTRY-IMMUTABLE` with a message that says what is missing |
| `migrations/versions/0016_lock_second_door.py` | replaces both functions; a downgrade refuses without an explicit decision, because it restores D-89 |
| `service.reverse_entry` | **unchanged** — it already posts the reversal before it marks, so it already satisfied the evidence rule |

The two triggers now split the rule by ownership and neither leans on the other: the lock states what may change
inside a locked period, the guard states what a mark must be. Nothing about an amount can move through the door
(the lines are separately frozen) and a `REVERSAL` entry still cannot be **posted** into a locked month.

## The proof

`backend/tests/integration/test_locked_reversal.py` — **9 tests** against PostgreSQL 16.2:

| Test | Asserts |
|---|---|
| `test_the_reversal_of_a_closed_month_is_recorded_and_the_month_does_not_move` | the reversal lands in February; the January balance sheet reads **identically** before and after; the pair nets to zero over both months |
| `test_a_mark_that_names_nothing_is_refused` | a random uuid and `NULL` are both refused |
| `test_the_mark_must_name_the_reversal_of_this_entry` | another entry's reversal, and a manual entry, are not evidence |
| `test_the_door_does_not_admit_a_draft_reversal` | only a **posted** reversal counts |
| `test_a_reversal_cannot_be_posted_into_the_closed_month` | the door is on the recording, not the reversal |
| `test_a_new_posting_still_cannot_enter_the_closed_month` | trading is still refused |
| `test_a_description_cannot_be_changed_while_the_mark_is_applied` | metadata only |
| `test_an_entry_cannot_be_reversed_twice`, `test_a_draft_cannot_be_reversed` | the service's own discipline is intact |

`backend/tests/rls/rls_finance.test.mjs` — **49 assertions** (was 43), six new: the recording of a reversal is
admitted into the locked month, and the four near-misses (no entry, a random id, a manual entry, a rewritten
description) plus a late `REVERSAL` posting are refused.

`backend/tests/rls/rls_finance_control.test.mjs` — **22 assertions** (was 17), **control E**: with
`fin.guard_entry_immutable` replaced by a permissive function inside a rolled-back transaction, the **lock alone**
still admits the mark and still refuses a mark that rewrites the description; after rollback an unevidenced mark
is refused again. That is what proves the door is the lock's, and that it is exactly one transition wide.

**A test was corrected, not weakened**, with the reason written in it: E20's pinned limitation
(`test_a_closed_month_s_entry_cannot_be_marked_reversed`) now asserts the composed truth — a Dhaka tenant at
19:30Z on 31 January reverses a January entry **with no date given**, the reversal lands on 1 February, and the
mark is recorded. E20 and E21 compose rather than collide.

## Gates

| Gate | Result |
|---|---|
| `tools/run_pg_integration_checks.sh` | **PASS** — 414 integration tests on PostgreSQL 16.2 as `app_rw`, new `integration_locked_reversal.txt` stage |
| `tools/run_platform_checks.sh` | **PASS** — all platform checks green, ledger invariants **49**, negative controls **22** |
| `pytest` (everything) | **1024 passed** (was 1015); 612 without a database |
| `alembic upgrade head` on an empty database | **0001 → 0016**, both functions present, downgrade refused without an explicit decision |

No table, no column, no index, no route, no permission and no error code changed. Migrations `0001…0016`;
ADRs **30**.

## Open, unchanged

**D-83** (AR reconciliation all-time — **fixed by E22**, `docs/reviews/EPIC_E22.md`), **D-60**, **D-61**,
**D-73**, D-66's `/health/scheduler` half, email transport unproven — and **E07-8 / `ORG-01`** (multi-company, carrying D-62), which needs an owner decision
rather than more code. A period **reopen** remains absent by design (ADR-0026 §4, reaffirmed in ADR-0030): the
correction is a new entry, not a rewritten month.
