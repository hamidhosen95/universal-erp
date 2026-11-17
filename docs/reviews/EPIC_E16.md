# EPIC E16 — A year of closes: twelve months, and the arithmetic that compounds

**Status: delivered.** One query predicate, one parameter, one corrected pair of tests, twelve new tests.
No schema, no route, no permission, no migration — and the annual income statement stopped reading zero.

Every proof before this one is a **single period**: E10 a month of buying, E14 a month of selling, E15 the
path from an entry back to its document. A month is what the product closes, but a year is what it reports.
E16 closes twelve of them and reads the result — which is how it found **D-77**.

---

## 1. The finding, and why the epic exists

Before writing a test, the epic read `_MOVEMENT_SQL` and asked a plain question: *what does the income
statement do with a closing entry?*

It counted it. `_MOVEMENT_SQL` sums every posted line in the range, and a closing entry is a posted line —
and a closing entry is, by construction, **the inversion of every profit-and-loss account for the period**,
because that is what closing means.

```text
P&L 2026-01, before closing:  net result 1,000
post the closing entry for 2026-01 (correct period-end practice)
P&L 2026-01, after  closing:  net result 0        ← the trading month became nil
```

One month is bad enough — a closed month is exactly the month a statutory statement is asked for, and the
tenant cannot reissue it. Twelve months is worse: after a year of *correct* month-end closes, the annual
income statement reads **zero revenue and zero expense**, with the whole year sitting in retained earnings.
So the better the bookkeeping, the emptier the report. That is **D-77**, and it is why E16 is a defect epic
that happens to walk a year rather than a walk that happens to find something.

The balance sheet, the equity roll-forward and the trial balance were all **right** throughout, which is what
made it survivable and what made it stay hidden: nothing tied the P&L to them.

## 2. The fix, and the line it draws (ADR-0025 §2)

A closing entry belongs to the **balance sheet** and not to the **income statement**:

| Reader | Closing entries | Why |
|---|---|---|
| income statement (current and prior) | **excluded** | it reports trading; a closing entry is the *transfer* of the result, not a second result |
| balance sheet | included | retained earnings is *made of* closing entries |
| equity roll-forward | included | the transfer is the movement it exists to present |
| cash-flow statement | **excluded** | it derives its result from the P&L accounts, and a closing entry inverts exactly those |
| trial balance, close checklist | included | both read the whole ledger |

The implementation is three lines of predicate and one parameter:

```python
# reporting.py, `_MOVEMENT_SQL`
AND (CAST(:include_closing AS boolean) OR e.source_type <> 'CLOSING')

def _load_movements(session, tenant_id, *, start, end, include_closing: bool = True) -> list[Movement]:
```

The **default is include**. Every caller that reads the whole ledger is unchanged, and the two readers that
must not see a closing entry say so where they are written (`profit_and_loss`, current *and* prior, and
`cash_flow_statement`). A caller that forgets the parameter inherits the safe behaviour rather than the bug.

`equity_statement` needed a second load rather than a flag: its **rows** must contain the closing entries
(that is the movement into retained earnings) while the **result** printed beside them must be trading. It
now loads the range twice and passes `result_movements=` for the result only. `unclosed_result_at_end` still
falls to nil after a close, because that field means *"result still sitting on the P&L accounts"* — the
ledger's residue, closing entries included. Two numbers, one request, opposite answers, and the docstrings
now say which is which.

## 3. What the year proves

Acme Trading, twelve declared periods for 2026 with two for 2025 beside them, every sale cash and every
expense paid, so the bank equals retained earnings with nothing else on the sheet:

| | Revenue | Expense | Result | Retained earnings at period end |
|---|---|---:|---:|---:|
| 2025-11 | 5,000 | 2,000 | 3,000 | 3,000 |
| 2025-12 | 5,000 | 2,000 | 3,000 | **6,000** |
| 2026-01 … 2026-11 | 10,000 each | 4,000 each | 6,000 each | 6,000 → **72,000** |
| 2026-12 | 10,000 | 16,000 | **−6,000** | **66,000** |

2026 result **60,000** · 2025 result **6,000** · bank **66,000** = retained **66,000** · trial-balance
turnover **330,000 each side** (24 trading + 14 closing entries) · revenue and expense balances **0** at
31 December.

**December is a loss on purpose.** A cumulative figure that can only rise is not a cumulative figure, and the
one thing a year-end walk must show is retained earnings **falling** — 72,000 to 66,000 — while the year still
reports a profit of 60,000. A walk made of eleven identical profitable months would never have tested it.

## 4. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `backend/tests/integration/test_year_close.py` | **12** | AC1–AC8: the year after twelve closes; the year as the sum of its months; the prior year; retained earnings accumulating *and falling*; the sheet balancing at **every** month end with the result presented exactly once; the ledger at 31 December; comparatives; the equity roll-forward and the cash flow; a closed year refusing a second close and a locked period refusing a replay |
| `tests/integration/test_statements_and_close.py` | 1 corrected | the closing entry moves the result to retained earnings **and leaves the P&L at 600**, not nil |
| `tests/integration/test_analytics_and_drilldown.py` | 2 corrected | a closed month still reports 400 of trading; closing October does not close November; the equity statement's result survives its close |

The two corrected tests had asserted the old behaviour — *"the P&L must be empty after closing"* — and were
**corrected, not deleted**: they were true of the code and false about accounting. Their comments name E16
and D-77 so the next reader knows why they changed.

`evidence/finance/integration_year_close.txt` is the raw output, captured by
`tools/run_pg_integration_checks.sh` in the same run as every other finance file.

## 5. The checks the epic did not have to write

The year's statements cross-check themselves, and the test asserts the *cross-check*, not the arithmetic:

- the annual P&L equals the sum of the twelve monthly P&Ls, computed from a literal table (AC2);
- the equity statement's `result_for_period` equals the income statement's (AC7);
- the cash flow reconciles to the bank, and the bank equals retained earnings (AC4, AC7);
- the balance sheet balances at **all fourteen** month ends, not just the last (AC4).

That last one is the test that would have caught a compounding error in month three. A year-end check that
only looks at 31 December is a check that trusts eleven months it never read.

## 6. Numbers

| Measure | E15 | E16 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 949 / 109.02 s | **961 / 139.01 s** |
| — integration | 352 | **364** |
| — everything else | 597 | **597** (none added: the epic is a walk, not a unit) |
| OpenAPI surface | 130 ops / 104 paths | **130 / 104** (no route) |
| Permissions / migrations | 45 / `0001…0014` | **45 / `0001…0014`** (none added) |
| ADRs | 24 | **25** |
| `ruff check`, `ruff format --check`, `mypy app` | clean | clean (73 source files, 145 formatted) |
| Gate scripts | PASS | **PASS** (both) |

The epic's whole production change is `backend/app/finance/reporting.py`: **one predicate, one parameter,
two call sites, and a second movement load in `equity_statement`.**

## 7. What it found on the way

1. **D-77 — the annual statement read nil.** Fixed here (§2). The regression test is AC1.
2. **The cash-flow statement had the same defect and was not in the plan.** The first version of the test
   asserted the year's result beside a cash movement of 60,000 and got **0**: `build_cash_flow_statement`
   derives its result from the P&L accounts, so a closing entry cancelled it. Found by the oracle, fixed in
   the same predicate. The plan named the income statement; the ledger named two readers.
3. **`equity_statement`'s `result_for_period` had the same shape at one remove** — the obvious fix (exclude
   closing from the whole load) would have deleted the very rows the roll-forward exists to present, so the
   statement now loads twice (§2). Recorded because the *next* statement that mixes a residue with a
   movement will hit it.
4. **`unclosed_result_at_end` and `result_for_period` are different questions.** Before E16 they happened to
   agree in every test that existed. After a close they must not: the year's result is 60,000 and the residue
   on the P&L accounts is nil. The field names were already right; only the arithmetic was wrong.

## 8. Departures from the plan

1. **AC8 was rewritten.** The plan said a period "cannot be closed twice (`post_closing_entries` returns the
   same entry)". On the code, `post_closing_entries` on a **CLOSED** period raises `FIN-PERIOD-CLOSED` — the
   lock wins, and replay is only idempotent while the period is still open. The test now asserts what the
   product actually does: a closed year refuses a second close, a locked period refuses a replay, and
   re-running `run_close` returns `FAILED` naming `PERIOD_OPEN` as the failed step. The plan's version of AC8
   would have been a test asserting a behaviour the product does not have.
2. **Twelve tests, not thirteen.** Two planned tests (retained earnings at every month end, and the sheet
   presenting the result once) collapsed into one walk, because they read the same twelve sheets and a second
   loop over the same data proves nothing the first did not.
3. **The equity statement's second load** is not a departure from E16-1 but an elaboration of it: the
   rule changed one field, not the statement.

## 9. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (carries D-62), **D-83** (`ar.reconciliation()` is
  all-time, not as-at-date), **D-60**, **D-61**, **D-73**, D-66's `/health/scheduler` half, email transport
  unproven, and the owner decision owed on multi-company.
- **Named, not built:** fiscal-year *definition* (still the tenant's, per `EPIC_E04B.md` decisions 1–2 and
  E16-3), prior-year **restatement**, a year-end audit workflow, interim comparatives against budget, and
  closing a whole year in one entry — the product closes periods, and a year is a report about twelve of
  them, not a thirteenth close.
- **The next epic.** Four walks now exist and every statement in the product is tied to a document, a check
  and a year. What no epic has yet proved is **the boundary where the product refuses**: what happens when a
  statement is asked for a period that spans a closed year, when a posting arrives dated into a locked month,
  or when a tenant's periods are not contiguous. That is the shape of the next proof — the ledger is right;
  the question is whether its edges are.
