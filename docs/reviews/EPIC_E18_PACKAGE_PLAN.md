# EPIC E18 — The package a client receives: the set that must agree with itself

**Status: delivered.** This document was the gate; the build proceeded on it under the owner's standing
instruction (*proceed through the upcoming phases without confirmation*). The delivery record is
[`EPIC_E18.md`](EPIC_E18.md) and the decision is ADR-0027; §5 of the delivery record names where the build
departed from this plan — chiefly a comparative column the plan did not think to ask for.

**What this epic is.** E04d built the notes, the schedules and `/finance/statements/package` five epics ago,
and every epic since has grown underneath it: receivables, payables, procurement, the accrual, the close, the
year, the lock. The package is the one surface a **client receives** — the set of statements and notes that
leaves the building — and it is the only surface that has never been proved as a whole. This epic assembles
it for a closed year and reads it back.

It found a defect in the first five minutes, and the defect is the same one E16 found, one layer down.

## 1. The finding, before the walk

```
period 2026-11:  bank 5,000 revenue, 2,000 expense        ← trading, result 3,000
notes_for_period(2026-11)                    →  note N1 revenue 5,000  · ties
post_closing_entries(2026-11)                (correct period-end practice, epics E16/E17)
notes_for_period(2026-11)                    →  FIN-NOTE-SCHEDULE-MISMATCH
statement_package(2026-11)                   →  FIN-NOTE-SCHEDULE-MISMATCH
```

The notes layer has **its own query** over `fin.journal_line` — deliberately not the statement engine's
(`_LEDGER_SQL`, "so that a disagreement between the two is detectable rather than invisible") — and that
query summed every posted line in the range. A closing entry is a posted line. So after a close the revenue
schedule read **0** while the income statement read **5,000**, the tie-out fired correctly, and **the entire
package was withheld**.

That is **D-85**, and its shape is exactly D-77's (epic E16): a second implementation of "sum the posted
lines" that had not been told what a closing entry is. The second implementation did its job — it *caught*
the disagreement — which is why the product refused instead of printing a wrong note. But the refusal lands
on the one occasion the package exists for: **after the year is closed**.

## 2. The second finding: the set has never had to agree with itself

`statement_package` returns four statements and a note set, each of which validates **itself**: the balance
sheet checks the accounting equation, the cash flow reconciles to the cash accounts, the equity statement
reconciles to the ledger, the notes check every schedule. Nothing checks that the four agree **with each
other**.

E16's defect is precisely the class that check catches: a package whose income statement reads 0 beside a
balance sheet holding 66,000 of retained earnings is internally well-formed four times over. A year of
closes plus a P&L that ignores closing entries would have printed 0 and passed every check the package had.

So the package gains **two named checks**, in the checklist vocabulary the product already uses
(ADR-0023, ADR-0024):

| Check | What it compares | What it catches |
|---|---|---|
| `RESULT_TIES` | the income statement's `net_result` against the equity statement's `result_for_period` | one statement computing the result over a different range, or under a different rule (D-77's exact shape) |
| `SHEET_TIES` | the balance sheet's presented result line against the equity statement's `unclosed_result_at_end` | the result presented twice, or presented nowhere, or a transfer applied to one side only |

A `FAILED` check **withholds the package** (`FIN-PACKAGE-UNRECONCILED`), because the package is the
deliverable and a set that disagrees must not leave the building. That is the opposite of E15's rule for a
trace (report the break, do not refuse) and for the same reason: a trace is a diagnostic, a package is a
published set.

## 3. What the year must show

The E16/E17 oracle, assembled as the client receives it — twelve 2026 months with 2025 beside them, all
closed, all transferred:

| The package must say | |
|---|---|
| income statement, 2026 | revenue 120,000 · expense 60,000 · **result 60,000** |
| income statement, prior | **6,000** |
| balance sheet at 31 December 2026 | bank **66,000** = retained earnings **66,000**, balanced, nothing else |
| equity statement | result **60,000** · unclosed **nil** · closing equity **66,000** |
| cash flow | reconciled, `net_cash_flow` **60,000**, cash movement **60,000** |
| notes | every schedule ties **after** the closes; revenue note **120,000**, expense note **60,000** |
| checks | `RESULT_TIES: PASSED`, `SHEET_TIES: PASSED` |
| coverage | every caption with a balance has a note |

And the same book before the closes must produce the same trading figures with `unclosed_result_at_end =
60,000` — a package whose notes only work in one of the two states is half a package.

## 4. Where the proof lives

- `backend/tests/integration/test_package_after_close.py` — the annual package, closed and open, against the
  table in §3, plus the doctored-set refusal.
- `backend/tests/unit/test_package_checks.py` — the two checks on constructed statements, including the
  failure direction of each (a check that never fails is decoration).
- `evidence/finance/integration_package.txt` — raw output from `tools/run_pg_integration_checks.sh`.
- `docs/reviews/EPIC_E18.md` and ADR-0027.

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E18-1** | What a closing entry does to a *schedule* | Nothing: the notes' **range** sums exclude it for profit-and-loss accounts, exactly as the income statement does (ADR-0025). Their **cumulative** sums keep it, because retained earnings on the balance sheet is made of it. |
| **E18-2** | Whether the package checks itself | Yes — two named checks, both numbers, `PASSED`/`FAILED`. The package has to agree with itself before a client can. |
| **E18-3** | Report or refuse | **Refuse** (`FIN-PACKAGE-UNRECONCILED`, 422). E15's report-don't-raise rule is for diagnostics; this is the deliverable. |
| **E18-4** | Coverage | Unchanged: captions with a balance, on the two statements that have captions. Cash-flow categories are balance-sheet sections and are covered through them; equity lines are not separately covered — named in §6, not built. |
| **E18-5** | Scope | `notes.py` and one new error code. **No schema**: the defect is a query and the checks are arithmetic. |
| **E18-6** | What "the package" means | The JSON contract the API returns. Rendering it to a document (PDF, OOXML) is a different epic with a different owner decision. |

## 6. Non-goals, named

A renderer (PDF/HTML/OOXML) for the package, a signed or sealed package, statutory note *content* (the
product still ships no disclosure wording — owner decision D-1 in `EPIC_E04.md`), a comparative column on
every statement in the package (the income statement has one; the others do not), and coverage of equity or
cash-flow lines as separate captions.
