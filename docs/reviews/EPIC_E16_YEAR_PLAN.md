# EPIC E16 — A year of closes: twelve months, and the arithmetic that compounds

**Status: delivered.** This document was the gate; the build proceeded on it under the owner's standing
instruction (*proceed through the upcoming phases without confirmation*). The delivery record is
[`EPIC_E16.md`](EPIC_E16.md), the decision is ADR-0025, and §8 of the delivery record lists where the build
departed from this plan — the largest being **AC8**, which had assumed a replay of a closing entry is
idempotent on a locked period, when the lock wins and the replay is refused.

**What this epic exists to close.** Every proof so far is **one period**. E10 proved a month of buying, E14
a month of selling, E15 the path from an entry to its document. A month is the unit the product closes, but
it is not the unit anybody reports: statutory statements are annual, retained earnings is a thing that
**accumulates**, and comparatives are a year against last year.

A year is where a close's arithmetic compounds instead of resetting, and where a mistake that cancels inside
one period stops cancelling. The first thing this epic did — before writing a test — was to read the code
that produces an income statement and ask what it does with a **closing entry**.

## 1. The finding, before the walk

`_MOVEMENT_SQL` summed every posted line in the range. A closing entry is a posted line. And a closing
entry is, by construction, the **inversion of every profit-and-loss account for the period** — that is what
closing means.

So, on the code as E15 left it:

```text
P&L 2026-01, before closing:  net result 1,000
post the closing entry for 2026-01 (correct period-end practice)
P&L 2026-01, after  closing:  net result 0        ← the trading month became nil
```

One period is bad enough — a tenant cannot reissue a statement for a closed month, which is exactly when a
statutory report is asked for. Twelve periods is worse: after a year of correct month-end closes, the
**annual income statement reads zero revenue and zero expense**, with the whole year sitting in retained
earnings. That is defect **D-77**, and it is the reason this epic exists rather than being a mere walk.

## 2. The fix, and the line it draws

A closing entry belongs to the **balance sheet** and not to the **income statement**:

| Reader | Closing entries | Why |
|---|---|---|
| income statement | **excluded** | it reports trading; a closing entry is the transfer of the result, not a second result |
| balance sheet | **included** | retained earnings is *made of* closing entries |
| equity roll-forward | included | the transfer is the movement it exists to present |
| trial balance, close checklist | included | both read the whole ledger |
| cash flow | included (and inert) | a closing entry touches no cash account |

`_load_movements` gains one parameter, defaulting to **include**, and only `profit_and_loss` passes
`False` — for the current period and for its comparison, so comparatives are computed on the same rule. A
parameter with a safe default means the next reader of the ledger cannot inherit the bug by forgetting it.

## 3. What the year must show

Acme Trading, calendar 2026 with 2025 beside it, all trading settled in cash so the figures can be checked
without a subledger:

| | Revenue | Expense | Result | Retained earnings at period end |
|---|---|---:|---:|---:|
| 2025-11 | 5,000 | 2,000 | 3,000 | 3,000 |
| 2025-12 | 5,000 | 2,000 | 3,000 | **6,000** |
| 2026-01 … 2026-11 (eleven months) | 10,000 each | 4,000 each | 6,000 each | 6,000 → 72,000 |
| 2026-12 | 10,000 | 16,000 | **−6,000** | **66,000** |

- **2026 result: 60,000** (66,000 of trading profit less December's 6,000 loss).
- **Bank and retained earnings at 31 December 2026: 66,000 each** — the two sides of a sheet with no other
  accounts, which is the strongest form of the balance-sheet check there is.
- **Trial balance turnover for the two years: 330,000 on each side** (24 trading entries, 14 closing
  entries; every entry balanced, so the total is the sum of their debits).
- **2025 result: 6,000**, presented as the comparative beside 2026's 60,000.

## 4. Acceptance criteria

- **AC1** — the year's income statement is **60,000**, not zero, after all twelve monthly closes
  (defect D-77's regression test).
- **AC2** — the annual statement equals the sum of the twelve monthly statements, computed from a literal
  table: 11 × 6,000 + (−6,000).
- **AC3** — retained earnings at 31 December 2026 is **66,000**, and it moved through every month's value in
  §3 — including December, where it **fell** by 6,000. A cumulative figure that can only rise is not a
  cumulative figure.
- **AC4** — the balance sheet balances at **every** month end in the walk, and presents the result exactly
  once at each: the unclosed month's result as a result line, the closed months' as retained earnings.
- **AC5** — the trial balance at 31 December turns over **330,000** on each side, and the revenue and
  expense accounts are **zero** after their year's closes (a closing entry zeroes them; the balance sheet
  proves where the money went).
- **AC6** — the 2026 statement with 2025 as its comparison period shows **prior 6,000** beside **current
  60,000**, line by line, computed under the same exclusion rule.
- **AC7** — the equity statement rolls 6,000 forward to 66,000 and ties to the year's result; the cash-flow
  statement reconciles, and neither is disturbed by the fourteen closing entries.
- **AC8** — a period cannot be closed twice (`post_closing_entries` returns the same entry), and a closing
  entry for a period that is already locked is refused.

## 5. Where the proof lives

- `backend/tests/integration/test_year_close.py` — the two-year walk, with the §3 table as the oracle.
- `evidence/finance/integration_year_close.txt` — its raw output, from
  `tools/run_pg_integration_checks.sh`.
- The two existing tests that asserted *"the P&L must be empty after closing"* are **corrected**, not
  weakened: they now assert the trading result survives its close, and the balance sheet carries the
  transfer. Their comments name E16 and D-77.
- `docs/reviews/EPIC_E16.md` and ADR-0025.

## 6. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E16-1** | Where a closing entry belongs | The balance sheet, the equity roll-forward, the trial balance and the checklist; **not** the income statement. Implemented as a parameter with a safe default (§2). |
| **E16-2** | The monthly close order | Trading → closing entry → `run_close`, in month order. The product does not *enforce* order (a tenant may close in arrears); the walk does it correctly, and the test asserts that an out-of-order close is not silently accepted as a substitute. |
| **E16-3** | What a year means | The tenant's own periods. **No calendar is assumed**: the walk declares twelve monthly periods for 2026 and two for 2025 because that is what this tenant decided (owner decisions 1–2 in `EPIC_E04B.md` still stand — the fiscal year is theirs). |
| **E16-4** | Cash only | Every sale is cash and every expense is paid, so the year's bank equals its retained earnings. A subledger would add two variables and prove nothing extra about *closing*; E10 and E14 already prove those. |
| **E16-5** | Scope of the fix | `reporting.py` only. No schema, no route, no permission, no migration: the exclusion is a query predicate, and the ledger keeps every closing entry. |
| **E16-6** | A defect that would need schema | Stopped, numbered, reported (§7 of the delivery record), not patched inside the test. |

## 7. Non-goals, named

Fiscal-year *definition* (owner decision), interim-statement comparatives against budget, a year-end audit
workflow, prior-year restatement, and closing an entire year in one entry (the product closes periods, and
a year is a report about twelve of them — not a thirteenth close).
