# EPIC E17 — The edges: the door that only opened one way

**Status: delivered.** This document was the gate; the build proceeded on it under the owner's standing
instruction (*proceed through the upcoming phases without confirmation*). The delivery record is
[`EPIC_E17.md`](EPIC_E17.md), the decision is ADR-0026, and §7 of the delivery record lists where the build
departed from this plan — including the rewrite of one of E16's own acceptance tests, which asserted a
refusal this epic deliberately removed.

**What this epic is.** E10, E14, E15 and E16 each walked a *normal* path: a month of buying, a month of
selling, a path through one entry, a year of closes. Every one of them did the right thing in the right
order. This epic walks the paths a tenant reaches by accident, by policy, or after the fact — a date no
period covers, two periods that share a day, and a period locked before its result was transferred.

The first of those is a **defect**, and finding it needs no new code: a `run_close` that locks a period
whose profit-and-loss accounts still hold a result leaves that result with **nowhere to go**.

## 1. The finding, before the walk

```
period 2026-01: bank 1,000 revenue, 400 expense               ← trading, result 600
run_close("2026-01")  →  six steps, all PASSED or SKIPPED     →  status CLOSED, period locked
post_closing_entries("2026-01")  →  FIN-PERIOD-CLOSED: period 2026-01 is CLOSED;
                                    a closing entry needs an open period
```

There is no reopen. The database refuses **any** journal insert dated inside that period
(`fin.assert_period_open`), and `post_closing_entries` refuses before the database is even asked. So:

- the period's **result (600) can never reach retained earnings**;
- `equity_statement` reports `unclosed_result_at_end = 600` and `closing_equity = 0`, and will say so
  **forever**;
- the checklist said nothing. Six steps, no failure, a clean lock.

Worse than the arithmetic is the policy it forbids. The most common close in the world is *"lock the month,
post the closing entries at year end"*. On this engine that practice was not merely unsupported — it was a
one-way door that destroyed the result silently. The only working order was E16's: transfer, then lock.

That is **D-84**, and it is a schema fact, not a service oversight: the refusal lives in a trigger, so the
exception has to live there too (§5, E17-6).

## 2. What the lock is for

The lock exists to stop **trading** from changing a period that has been reported: an invoice posted into a
locked January changes January's revenue and therefore January's statement. A closing entry is not trading.
It moves a result that is already computed into equity, and E16 established that the income statement does
not read it at all:

| Reader | Closing entry | Trading entry |
|---|---|---|
| income statement (current, prior) | **invisible** (E16-1) | changes the period's result |
| balance sheet | retained earnings moves, result line falls | changes the period's positions |
| cash flow | invisible (touches no cash account) | changes the period's flows |

So the exception opens exactly one door and leaves the wall intact:

```
allowed   source_type = 'CLOSING'
          AND closes_period_id = the period being entered
          AND entry_date = that period's ends_on
refused   everything else, including a CLOSING entry dated anywhere but its own period end,
          a CLOSING entry naming someone else's period, and every trading source type
```

## 3. What the year must show now

The same two-year walk as E16, but closed the other way round — the way a tenant actually works:

1. trade January … December 2026, nothing closed;
2. `run_close` every month: twelve clean locks, twelve results unclosed, `unclosed_result_at_end` 60,000;
3. at year end, `post_closing_entries` for each of the twelve months **in order**, all of them locked;
4. the year's income statement still reads **60,000** (E16-1 held: the transfer did not touch it);
5. retained earnings reads **66,000** at 31 December, including the two 2025 months;
6. the trial balance still turns over **330,000** a side and revenue and expense are **nil**;
7. the balance sheet balances at 31 December, and at **every** month end it did before the transfer.

That is the same oracle as E16, reached through the door E16 could not open. If the numbers differ by a
paisa, either E16 or E17 is wrong.

## 4. The edges that were already right, and are now proved

| Edge | What happens | Where it is proved |
|---|---|---|
| a posting dated in a **gap** between periods | `FIN-PERIOD-NOT-FOUND`, naming the date and saying to create a period | AC3 |
| two periods sharing **one day** (1–31 Jan, 31 Jan–28 Feb) | `FIN-PERIOD-OVERLAP` — the classic off-by-one, refused | AC3 |
| a period whose `ends_on` precedes its `starts_on` | `VALIDATION-FAILED` before the row is written | AC3 |
| a period with **no** profit-and-loss movement | `FIN-CLOSE-BLOCKED`: there is nothing to transfer, and an empty closing entry would be a lie | AC4 |
| a **locked** period, after this epic | a trading entry is still refused; only the transfer is let in | AC2, AC6 |
| a statement for a range **no period covers** | an empty statement, not an error — a report is a query, a posting is not | AC7 |

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E17-1** | Which door the lock opens | One: a `CLOSING` entry whose `closes_period_id` is that period and whose date is exactly its `ends_on`. Narrower is expressible in SQL, and wider is a hole. |
| **E17-2** | What the transfer changes | Two lines of the locked period's balance sheet — retained earnings up, unclosed result down. Its **trading** figures cannot move, because the income statement never read the entry (E16-1). |
| **E17-3** | Direction of the door | One-way **by design**: a reversal is a trading-date event and cannot enter a locked period. A wrong transfer is corrected by an adjusting entry in the next open period, which is what an accountant would do. Recorded, not hidden. |
| **E17-4** | Does the checklist block? | **No.** It gains a seventh step, `RESULT_TRANSFERRED` (`PASSED` when the residue is nil, `SKIPPED` with the amount when it is not). An untransferred result is a legitimate state E16 already presents; blocking would rewrite E10's and E14's close contract, which is a different decision and not this epic's. |
| **E17-5** | What is *not* changed | The gap, overlap, backwards-period, empty-period and locked-trading refusals (§4). They were right; they are proved, and this epic changes none of them. |
| **E17-6** | Where the exception lives | In the trigger that made the refusal, plus the one service path that posts a closing entry. E16-6 stopped at a schema-needing defect because E16 was a report; E17 is the epic that owns this one, so it ships a migration, a downgrade and a negative control. |

## 6. Where the proof lives

- `backend/tests/integration/test_period_boundaries.py` — AC1–AC7, including the twelve-lock-then-transfer walk.
- `backend/tests/rls/rls_finance_control.test.mjs` — the negative controls: the exception cannot be widened
  to a trading entry, a mid-period closing date, or another period's id.
- `evidence/finance/integration_period_boundaries.txt` and the regenerated `ledger_negative_controls.txt`.
- `docs/reviews/EPIC_E17.md` and ADR-0026.

## 7. Non-goals, named

Reopening a locked period (the product has no reopen, and an adjustment in the next open period is the
answer), posting a closing entry that sweeps more than one period (E16-3: a year is a report about twelve
periods), backdating a *trading* entry with a privileged override, and any change to the fiscal calendar,
which remains the tenant's decision.
