# EPIC E18 — The package a client receives: the set that must agree with itself

**Status: delivered.** One `FILTER` clause, two named checks, one new error code, a comparative column, 8 new
integration tests and 5 unit tests — and the annual set a client receives can be produced again once the year
is closed.

The package has existed since E04d and has never been proved as a whole, while five epics grew underneath it
(receivables, payables, the accrual, the year, the lock). It is the one surface that **leaves the building**,
so it is the one surface where "each part is correct" is not enough.

---

## 1. The finding, before the walk

```
period 2026-11:  bank 5,000 revenue, 2,000 expense            ← trading, result 3,000
notes_for_period(2026-11)      →  revenue schedule 5,000 · ties
post_closing_entries(2026-11)  (correct period-end practice, epics E16 and E17)
notes_for_period(2026-11)      →  FIN-NOTE-SCHEDULE-MISMATCH
statement_package(2026-11)     →  FIN-NOTE-SCHEDULE-MISMATCH      ← the whole set is withheld
```

The notes layer has **its own** aggregation of `fin.journal_line` — independent of the statement engine on
purpose, so that a disagreement between the two is detectable rather than invisible — and it summed every
posted line in the range. A closing entry is a posted line. So the schedule read **0** against a statement
that read **5,000**, the tie-out fired, and the package refused.

That is **D-85**, and it is D-77's shape one layer down: a second implementation of "sum the posted lines"
that had not been told what a closing entry is. The second implementation worked — it *caught* the
disagreement, which is why the product refused instead of printing a wrong note — but the refusal lands on
the one occasion the package exists for: **after the year is closed**.

## 2. The second finding: the set never had to agree with itself

`statement_package` returns four statements and a note set, each validating **itself**: the sheet checks the
accounting equation, the cash flow reconciles to the cash accounts, the equity statement reconciles to the
ledger, the schedules tie to their captions. Nothing compared one statement with another — and D-77 is
exactly the defect that survives that omission. A package whose income statement reads 0 beside a balance
sheet holding 66,000 of retained earnings is internally well-formed four times over.

Two checks now close that, in the vocabulary the close and the trace already use (a code, a status, both
numbers):

| Check | Compares | Catches |
|---|---|---|
| `RESULT_TIES` | income statement `net_result` ↔ equity `result_for_period` | a statement computing the result over a different range or rule — D-77's shape |
| `SHEET_TIES` | balance sheet's presented result ↔ equity `unclosed_result_at_end` | the result presented twice, nowhere, or a transfer applied to one side only |

A `FAILED` check **withholds the package** (`FIN-PACKAGE-UNRECONCILED`). That is the opposite of E15's
report-don't-raise rule, deliberately: a trace is a diagnostic, a package is the deliverable.

## 3. What the set says

The E16/E17 oracle, read as a written set — twelve 2026 months with 2025 beside them, all closed, all
transferred:

| The package | |
|---|---|
| income statement, 2026 | revenue 120,000 · expense 60,000 · **result 60,000** |
| income statement, prior | **6,000** |
| balance sheet at 31 December 2026 | bank **66,000** = retained earnings **66,000**, balanced, nothing else |
| equity statement | result **60,000** · unclosed **nil** · closing equity **66,000** |
| cash flow | reconciled · net **60,000** · cash movement **60,000** |
| notes | revenue **120,000** · expenses **60,000** · cash **66,000** · retained **66,000** — all **tied after the closes** |
| checks | `RESULT_TIES: PASSED` · `SHEET_TIES: PASSED` |
| coverage | every caption with a balance has a note (`complete: true`) |

And the **same book before the closes** must say the same thing about the trading, with
`unclosed_result_at_end = 66,000` and `closing_equity = 0` — a package whose notes only work in one of the
two states is half a package. Both are asserted.

## 4. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `backend/tests/integration/test_package_after_close.py` | **8** | the year-end package after twelve closes (D-85's regression test); every schedule tying; the figures of E16 read as a set; the two checks passing; an open month presenting its result once; a doctored equity statement refusing the set in **both** directions; the same book before the closes |
| `backend/tests/unit/test_package_checks.py` | **5** | the checks on constructed statements — the passing set, the unclosed-but-not-transferred set, and each failure direction, because a check that cannot fail is decoration |

The doctored-set tests use the shape of D-77 itself: `RESULT_TIES` fails when the income statement reports the
trading and the equity statement reports nil; `SHEET_TIES` fails when the transfer reached equity and the
sheet still presents the result.

## 5. Departures from the plan

1. **A comparative column was added** (§4 of the plan did not name it). The first version of the test asked
   for the 2025 column and the package had no way to accept one: `prior_start`/`prior_end` now reach
   `profit_and_loss` through the service and the route. An annual package without comparatives is not the
   set a client receives.
2. **No API test was added for the route.** The route's stub layer returns a package without a database, and
   the shape changed only by an additive `checks` list; the behaviour is proved where it can fail, against a
   real book.
3. **Coverage was left alone** (E18-4). It counts captions with a balance on the two statements that have
   captions; cash-flow categories are balance-sheet sections and are covered through them.

## 6. Numbers

| Measure | E17 | E18 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 976 / 105.17 s | **990 / 155.42 s** |
| — integration | 379 | **387** |
| — everything else | 597 | **602** (5 unit tests for the checks) |
| OpenAPI surface | 130 ops / 104 paths | **130 / 104** (no route added; two query parameters) |
| Permissions | 45 | **45** (none added) |
| Migrations | `0001…0015` | **`0001…0015`** (no schema change) |
| Error codes | — | **+1** (`FIN-PACKAGE-UNRECONCILED`, 422) |
| ADRs | 26 | **27** |
| `ruff check`, `ruff format --check`, `mypy app` | clean | clean (73 source files) |
| Gate scripts | PASS | **PASS** (both) |

## 7. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (carries D-62), **D-83** (`ar.reconciliation()` is
  all-time, not as-at-date), **D-60**, **D-61**, **D-73**, D-66's `/health/scheduler` half, email transport
  unproven.
- **Named, not built:** a **renderer** for the package (PDF/OOXML, and with it a signed or sealed set),
  statutory note *content* (still the tenant's own words — owner decision D-1 in `EPIC_E04.md`), comparatives
  on the balance sheet, equity and cash-flow statements, and coverage of equity or cash-flow lines as
  separate captions.
- **The next epic.** Six walks, a boundary and a deliverable now exist. What the product still cannot do is
  the thing every one of them quietly assumes: **run for a second tenant in the same deployment while the
  first is working** — not isolation (E01/E02 proved that), but *concurrency*: two writers, one ledger,
  sequence integrity and period closure under contention. Every proof so far has run sequentially, and the
  suite says so in its own evidence notes.
