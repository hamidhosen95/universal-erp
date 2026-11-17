# EPIC E17 — The edges: the door that only opened one way

**Status: delivered.** One trigger function, one service parameter, a seventh checklist step, 15 new
integration tests and 7 new negative assertions — and the most ordinary close in the world now works.

E10, E14, E15 and E16 each walked a *normal* path in the right order. This epic walked the paths a tenant
reaches by accident or by policy, and the one that mattered was the policy.

---

## 1. The finding, before the walk

```
period 2026-01:  bank 1,000 revenue, 400 expense          ← trading, result 600
run_close("2026-01")   →  six steps, none failed  →  CLOSED, period locked
post_closing_entries("2026-01")  →  FIN-PERIOD-CLOSED: a closing entry needs an open period
```

No reopen exists. `fin.assert_period_open` refuses **any** row dated inside that period, and
`post_closing_entries` refuses before the database is asked. So the result (600) could never reach retained
earnings: the equity statement reported `unclosed_result_at_end = 600` and `closing_equity = 0`, forever,
correctly, and the checklist said nothing at all.

That is **D-84**. And its real cost is the practice it forbade. *"Lock the months, transfer at year end"* is
the ordinary close; on this engine it silently destroyed the result and permitted only E16's order
(transfer, then lock). The refusal was in a trigger, so the fix had to be too (ADR-0026 §2).

## 2. The fix: one door, exactly one entry wide

| Write into a locked period | Before E17 | After |
|---|---|---|
| trading (`MANUAL`, `AR_DOCUMENT`, `PRC_RECEIPT`, …) | refused | **refused** |
| `CLOSING`, naming that period, dated its `ends_on` | refused | **accepted** |
| `CLOSING` dated mid-period | refused | refused |
| `CLOSING` naming a different period | refused | refused |
| `REVERSAL` of a closing entry | refused | refused (ADR-0026 §4: the door is one-way) |

The last row is a decision, not an omission: a reversal is a trading-date event, and admitting it would let
anybody restate a reported month. A wrong transfer is corrected by an adjusting entry in the next open
period.

**What a transfer can change in a locked period** — the whole safety argument, in four lines: the income
statement does not read it (E16-1), the trial balance still balances, cash does not move, and retained
earnings receives what the period earned. Nothing a period *reported as trading* can change.

## 3. What the epic proves

**The same oracle as E16, reached through the other door.** Trade fourteen months, `run_close` every one of
them with nothing transferred (twelve of them locking), then transfer all fourteen, in order, into
already-locked periods:

| | E16 (transfer, then lock) | E17 (lock, then transfer) |
|---|---:|---:|
| 2026 result | 60,000 | **60,000** |
| prior year (2025) | 6,000 | **6,000** |
| retained earnings at 31 Dec 2026 | 66,000 | **66,000** |
| bank at 31 Dec 2026 | 66,000 | **66,000** |
| trial-balance turnover, each side | 330,000 | **330,000** |
| revenue / expense at 31 Dec | nil | **nil** |
| balance sheet balanced at every month end | yes | **yes** |
| `unclosed_result_at_end` | nil | **nil** |

If the two columns differ by a paisa, one of the epics is wrong.

## 4. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `backend/tests/integration/test_period_boundaries.py` | **15** | AC1–AC7: the year locked before its transfers; the lock still refusing trading; the door's three near-misses; idempotent replay after the lock; a date in a gap; two periods sharing one day; a backwards period; a period with nothing to close; the seventh step passing when the other order was used; the trial balance and the sheet; the equity statement and the comparatives; a report over a range no period covers |
| `backend/tests/rls/rls_finance_control.test.mjs` | **7 new** (control D) | the same rules with the service bypassed and raw SQL: the transfer is accepted, the three near-misses are refused, the open period still admits trading, and replacing the trigger with a permissive function lets a trading entry into a locked period — so the guard is what refuses, not the caller |

`evidence/finance/integration_period_boundaries.txt`, `evidence/finance/ledger_negative_controls.txt`
(now **18** assertions) and `evidence/finance/migration_0015.txt` are the raw captures, from
`tools/run_pg_integration_checks.sh` and `tools/run_platform_checks.sh`.

## 5. The edges that were already right

Proved here, changed nowhere (§5 of the plan):

| Edge | Behaviour |
|---|---|
| a posting dated in a **gap** between periods | `FIN-PERIOD-NOT-FOUND`, naming the date and saying to create a period |
| two periods sharing **one day** | `FIN-PERIOD-OVERLAP` — the off-by-one a calendar-driven engine gets wrong is refused |
| a period that ends before it starts | `VALIDATION-FAILED`, before the row exists |
| a period with **no** profit-and-loss movement | `FIN-CLOSE-BLOCKED`: there is nothing to transfer, and an empty closing entry would be a lie |
| a statement over a range **no period covers** | empty, not an error — a report is a query, a posting is a claim about the book |

## 6. The seventh step

`run_close` knew about drafts, mappings, the ledger, the accrual and receivables. It did not know about the
result. It does now:

```
PERIOD_OPEN · NO_DRAFT_ENTRIES · ALL_BALANCES_MAPPED · LEDGER_BALANCED · GRIR_RECONCILED · AR_RECONCILED
            · RESULT_TRANSFERRED   ← SKIPPED, "600.0000 of result is still unclosed; it stays transferable
                                       after the lock (post_closing_entries)"
```

`SKIPPED` and not `FAILED`: an untransferred result is a legitimate state E16 already presents, and blocking
on it would force one closing practice on every tenant and rewrite the close contract E10 and E14 proved.
`SKIPPED` and not `PASSED`: the amount is still sitting in the income statement, and the two must not print
the same (ADR-0019's rule, third application).

## 7. Departures from the plan

1. **E16's AC8 test was rewritten, not left alone.** It asserted that a closing replay against a locked
   period raises `FIN-PERIOD-CLOSED` — true before this epic, false after it, and the change is the point.
   It now asserts the replay is idempotent *after* the lock too, and says why in its docstring.
2. **Three tests that assert the checklist's shape were updated** (o2c, p2p, statements-and-close): the
   step list genuinely gains a member, and a test that hid that would be a test of the past.
3. **One extra proof the plan did not name**: the open period still accepts trading after control D's
   exception (`the open period still admits trading, so the guard is not refusing everything`). A guard
   that refuses everything passes every negative test, which is the failure mode of a negative control.

## 8. Numbers

| Measure | E16 | E17 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 961 / 139.01 s | **976 / 105.17 s** |
| — integration | 364 | **379** |
| — everything else | 597 | **597** (no unit test: the rule is a trigger and a service path, both exercised live) |
| OpenAPI surface | 130 ops / 104 paths | **130 / 104** (no route) |
| Permissions | 45 | **45** (none added) |
| Migrations | `0001…0014` | **`0001…0015`** (one function replaced) |
| ADRs | 25 | **26** |
| Ledger negative controls | 11 assertions | **18** |
| `ruff check`, `ruff format --check`, `mypy app` | clean | clean (73 source files, 147 formatted) |
| Gate scripts | PASS | **PASS** (both) |

## 9. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (carries D-62), **D-83** (`ar.reconciliation()` is
  all-time, not as-at-date), **D-60**, **D-61**, **D-73**, D-66's `/health/scheduler` half, and email
  transport unproven.
- **Named, not built:** reopening a locked period (an adjusting entry is the answer, not a reopen), a
  closing entry that sweeps several periods at once, a privileged override for backdated trading, and — the
  largest — **multi-company**, which is a decision rather than a build.
- **The next epic.** Five walks and a boundary now exist, and the ledger's arithmetic is proven from the
  document to the year to the edge of the lock. What is still unproven is the one surface that has been
  growing underneath every epic without a proof of its own: the **reporting package a client receives** —
  notes, schedules, the statement set, the coverage check — assembled for a real year, exported, and read
  back by somebody who was not there.
