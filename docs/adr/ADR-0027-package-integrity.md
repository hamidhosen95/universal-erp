# ADR-0027 — The package is a set: its statements must agree with each other, and a closing entry is not a schedule line

**Status:** accepted (epic E18). **Extends:** ADR-0023 (the checklist vocabulary), ADR-0024 (named checks),
ADR-0025 (a closing entry belongs to the balance sheet). **Supersedes:** nothing.

## Context

`/finance/statements/package` returns the four statements and the note set — the one surface a client
receives. Each component validates **itself**, and they validate well: the balance sheet checks the
accounting equation, the cash-flow statement reconciles to the cash accounts, the equity statement
reconciles to the ledger, every note schedule ties to its caption. Nothing compares one statement with
another, and nothing told the notes layer what a closing entry is.

Both gaps are the same defect family that epic E16 found in the income statement (D-77):

1. **The notes had their own query** (`_LEDGER_SQL`) — deliberately independent of the statement engine so a
   disagreement would be *detectable* — and it summed every posted line in the range. A closing entry is a
   posted line. So after a close a revenue schedule read **0** against a statement that read **5,000**; the
   tie-out fired correctly and **withheld the entire package**, on exactly the occasion a year-end set is
   asked for (defect **D-85**).
2. **The set had no check of its own.** A package whose income statement read nil beside a balance sheet
   holding the year's profit was internally well-formed four times over. D-77 would have shipped.

## Decision

### 1. A schedule's **range** excludes closing entries; its **cumulative** figure keeps them

The notes' query now reads:

```sql
SUM(l.base_debit) FILTER (
    WHERE e.entry_date BETWEEN :start_date AND :end_date
      AND (a.account_type NOT IN ('INCOME','EXPENSE') OR e.source_type <> 'CLOSING'))
```

That is ADR-0025's rule, applied to the second implementation of "sum the posted lines": a profit-and-loss
account's movement over a period is its **trading**, because that is what the income statement reports; a
balance-sheet account's cumulative balance includes every closing entry, because retained earnings *is*
their accumulation. The independent query stays independent — the tie-out is what makes a disagreement
visible, and the fix is in the arithmetic, not in the independence.

### 2. The package checks that its statements agree with each other

Two named checks, in the vocabulary the close and the trace already use (ADR-0023, ADR-0024) — a code, a
status, and a detail naming both numbers:

| Check | Compares | Catches |
|---|---|---|
| `RESULT_TIES` | the income statement's `net_result` against the equity statement's `result_for_period` | one statement computing the result over a different range or under a different rule — D-77's exact shape |
| `SHEET_TIES` | the balance sheet's presented result line against the equity statement's `unclosed_result_at_end` | the result presented twice, presented nowhere, or a transfer applied to one side only |

The checks are returned **in the package** when it passes, so a reader of a delivered set can see the two
comparisons that were made rather than taking them on trust.

### 3. A failed check withholds the package

`FIN-PACKAGE-UNRECONCILED` (422), naming the failed check and both figures. This is the **opposite** of
epic E15's rule (a trace reports a break and does not refuse), and deliberately so: a trace is a
**diagnostic**, and refusing it hides the finding behind an error; a package is the **deliverable**, and one
whose statements disagree must not leave the building. `statement_package`'s contract already said *"the
complete set, or the refusal of the component that cannot be trusted"* — E18 adds the sentence that says the
component might be the set itself.

### 4. The package carries its comparatives

`prior_start`/`prior_end` are accepted by the service and the route, and reach `profit_and_loss`, so an
annual package has the prior-year column computed by the same engine under the same exclusion rule
(ADR-0025 §2). An annual set without one is not statutory, and a tenant had no way to ask for one through
this route before.

### 5. No schema, one new error code

The defect is a query and the checks are arithmetic. Nothing in the ledger changes, nothing is migrated, and
a package assembled before this ADR is assembled correctly after it.

## Consequences

- **The year-end package can be produced after the year is closed** — the case it exists for.
- **The set can no longer disagree with itself and ship.** The check E16 had to write a two-year oracle to
  notice is now a property of the deliverable.
- **Two implementations of one rule must stay aligned.** The statement engine and the notes query both
  exclude closing entries from a period's trading; a test asserts they agree after twelve closes, and the
  tie-out refuses if they ever drift — which is precisely how D-85 was found.
- **A note that legitimately wants the closing entries** (retained earnings) reads its **cumulative**
  figure, so the rule is expressed per column rather than per query: the same note can tie on both sides.
- **Still open, named:** a renderer for the package (PDF/OOXML), a signed or sealed set, statutory note
  content (owner decision D-1, `EPIC_E04.md`), coverage of equity and cash-flow lines as separate captions,
  and comparatives on the balance sheet, equity and cash-flow statements — only the income statement has a
  comparison column today.
