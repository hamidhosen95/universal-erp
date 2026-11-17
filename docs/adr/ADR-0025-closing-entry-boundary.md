# ADR-0025 — A closing entry belongs to the balance sheet, and the income statement reports trading

**Status:** accepted (epic E16). **Extends:** ADR-0004 (the immutable ledger), ADR-0023 (the close reconciles
both sides of the ledger). **Supersedes:** nothing.

## Context

The income statement is computed from `fin.journal_line` over a date range (`_MOVEMENT_SQL`), summing every
posted line. A **closing entry** is also a posted line, and a closing entry is by construction the
**inversion of every profit-and-loss account for the period** — that is what closing means: the result is
transferred to retained earnings, so revenue and expense must end at nil.

Therefore a period that has been closed correctly reports **no revenue and no expense**. One month is already
wrong — a closed month is precisely the month a statutory statement is asked for. Across a year it is worse:
after twelve correct month-end closes, the **annual** income statement reads nil, with the whole year sitting
in retained earnings. The better the bookkeeping, the emptier the report. This was defect **D-77**.

The defect survived four epics of statement work because every test that asked *"is the close correct?"*
asked it of the **balance sheet** (ADR-0023), where closing entries are not merely harmless but constitutive:
retained earnings is *made of* them. Nothing asserted that the income statement still said something after a
close, and nothing compared it to the year.

## Decision

### 1. A closing entry is a balance-sheet fact

| Reader | Closing entries | Why |
|---|---|---|
| income statement — current **and** prior period | **excluded** | it reports **trading**; a closing entry is the *transfer* of a result, not a second result |
| balance sheet | included | retained earnings is the accumulation of closing entries |
| equity roll-forward | included | the transfer is the movement the statement exists to present |
| cash-flow statement | **excluded** | it derives its result from the P&L accounts, so a closing entry cancels it |
| trial balance, close checklist | included | both read the whole ledger, and a closing entry is part of it |

The test of the rule: **the exclusion must not change any total the ledger reports.** It changes only what
the income statement *says* about a period — from nothing to the thing it traded.

### 2. The default is to include, and the exception is written where it is meant

`_load_movements(..., include_closing: bool = True)`, implemented as one predicate:

```sql
AND (CAST(:include_closing AS boolean) OR e.source_type <> 'CLOSING')
```

The default **includes**, so every reader that wants the whole ledger is untouched, and a future reader
cannot inherit the bug by forgetting a parameter — it can only opt in to the exclusion, in the two places
that must, visibly:

- `profit_and_loss` (the current period and its comparison, so a comparative is computed under the same
  rule as the figure beside it);
- `cash_flow_statement`.

The alternative — excluding closing entries inside `_MOVEMENT_SQL` itself — was refused: the balance sheet
would have lost retained earnings, and the equity roll-forward would have had nothing to present.

### 3. A statement may need the same range twice, for two different questions

`equity_statement` presents **rows** (movements in equity, closing entries included) beside a **result**
(the period's trading). One load cannot serve both:

- with closing entries, the rows are right and `result_for_period` is nil;
- without them, the result is right and the transfer into retained earnings has vanished.

So it loads the range twice and passes `result_movements=` for the result alone. `unclosed_result_at_end`
keeps the **all-inclusive** load, because it answers a different question — *how much result is still sitting
on the P&L accounts* — and that residue correctly falls to nil once the result has been transferred.

**The two fields are not interchangeable, and before E16 every test made them look as though they were.**

### 4. No schema, no route, no permission, no migration

The exclusion is a query predicate over data the ledger already stores. Nothing is deleted, nothing is
re-tagged, and an entry posted by a closing before this decision is read correctly after it: `source_type`
has carried `'CLOSING'` since E04b. A product that had to migrate its history to fix a report would be
telling its users that the reports were right at the time they were issued, which is worse than the defect.

### 5. A year is a report about twelve periods, not a thirteenth close

The product closes **periods**. There is no year-close object, no annual closing entry, and E16 adds none:
retained earnings accumulates month by month, and "the year" is what twelve of those produce. Declaring
twelve monthly periods is the tenant's decision (`EPIC_E04B.md` decisions 1–2, E16-3) — no calendar is
assumed by the engine.

## Consequences

- **A closed period can be re-reported.** The month's income statement reads its trading again, so a
  statutory request in March for January's figures returns January's figures.
- **The annual statement is the sum of its months** — asserted against a literal table, not against the code
  it is checking.
- **Two readers changed behaviour and both are named in one predicate**, so the next statement that derives a
  result from the P&L accounts has an obvious precedent to follow.
- **`equity_statement` costs one extra query.** Accepted: an extra range scan is cheaper than a statement
  whose result and movements disagree.
- **The rule is now a thing a new statement can get wrong.** The mitigation is the parameter's safe default
  and this record; a new reader that wants to exclude closing entries must say so.
- **Still open, named:** prior-year **restatement** (rewriting history rather than re-reporting a period), a
  year-end audit workflow, and fiscal-year definition, which remains the owner's decision.
