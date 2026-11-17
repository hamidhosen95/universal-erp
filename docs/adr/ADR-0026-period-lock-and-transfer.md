# ADR-0026 — The period lock stops trading; the transfer of a result is not trading

**Status:** accepted (epic E17). **Extends:** ADR-0004 (the immutable ledger), ADR-0023 (the close
reconciles both sides of the ledger), ADR-0025 (a closing entry belongs to the balance sheet). **Supersedes:**
nothing.

## Context

A locked fiscal period refuses every journal entry dated inside it. That is the point of a lock: a period
that has been reported must not change underneath its report. The refusal was implemented twice — in the
service (`_find_period`, `post_closing_entries`) and in the database (`fin.assert_period_open`) — and
neither had an exception.

But one kind of entry is not a change to the period's trading: the **closing entry**. It moves a result
that has already been computed out of the profit-and-loss accounts and into retained earnings. Epic E16
established that the income statement does not read it at all (ADR-0025), so a closing entry cannot alter
a single figure the period reported as trade.

The two facts together produced a one-way door, and the most ordinary close in the world walks into it:

```
trade January                      revenue 1,000, expense 400   → result 600
run_close("2026-01")               six steps pass, period locked
post_closing_entries("2026-01")    FIN-PERIOD-CLOSED: a closing entry needs an open period
                                   … there is no reopen, and no later period can sweep it (D-19's fix)
```

The result was stranded **permanently**: `equity_statement` reported `unclosed_result_at_end = 600` and
`closing_equity = 0`, correctly, forever. Retained earnings could never receive it. That is defect
**D-84**, and it defeated the practice *"lock the months, transfer at year end"* — the common one — while
permitting only the order E16 happened to use.

## Decision

### 1. The lock has exactly one door, and it is an entry, not a source type

A row may be written into a period whose status is not `OPEN` only when **all** of the following hold:

- `source_type = 'CLOSING'`;
- `closes_period_id =` the period being entered (the entry names the period it closes);
- `entry_date =` that period's `ends_on` (the transfer is dated the period end, never mid-period).

Anything else is refused, with the same code and the same message as before. The three near-misses are
named and tested, because a wider exception would admit all three: a closing entry dated mid-period, a
closing entry naming a different period, and a trading entry carrying a closing entry's name.

### 2. The door is in the schema, because the wall is

The refusal lived in a trigger; an exception in the service alone would be a suggestion. `0015` replaces
`fin.assert_period_open()` and nothing else: no table, no column, no index, and no row changes meaning.

### 3. What a transfer may change in a locked period, and what it may not

| Figure | Before the transfer | After it |
|---|---|---|
| income statement (period, or year containing it) | the period's trading | **identical** — the entry is invisible to it (ADR-0025) |
| retained earnings on the balance sheet | excludes the result | includes it |
| unclosed result (`equity_statement`) | the result | nil |
| trial balance | balances | balances — the entry's debits equal its credits |
| any cash figure | — | unchanged: a closing entry touches no cash account |

That table *is* the safety argument. A transfer cannot restate a locked period's profit, its revenue, or
its cash; it can only put the profit where it belongs.

### 4. The door is one-way by design

There is no un-transfer. A reversal is a *trading-date* event: reversing a closing entry would have to be
dated inside a locked period, and admitting that would reopen the wall the lock is made of. A transfer
posted in error is corrected by an adjusting entry in the next open period — which is what an accountant
does, and what the ledger's reversal discipline already says about every other correction.

This asymmetry is accepted and recorded rather than engineered away. The alternative — allowing reversals
into locked periods — would let anybody restate a reported month by reversing what it contained.

### 5. The checklist names the residue, and does not block on it

`run_close` gains a seventh step, **`RESULT_TRANSFERRED`**:

- `PASSED` when the period's profit-and-loss accounts are nil (the result has been transferred, or there
  was nothing to transfer);
- `SKIPPED` with the amount when they are not — *"600.0000 of result is still unclosed; it stays
  transferable after the lock"*.

It does **not** block. An untransferred result is a legitimate state that E16 already presents on the
equity statement, and making it block would force one closing practice (transfer before every lock) on
every tenant and rewrite the close contract that E10 and E14 proved. What was wrong was never the
untransferred result; it was that the product locked the door behind it and said nothing. Now it says so.

## Consequences

- **The common close works.** Lock twelve months, then transfer twelve results — the E17 walk does exactly
  that and reaches E16's figures to the paisa: 60,000 of result, 66,000 of retained earnings, a balance
  sheet that balances at every month end, and revenue and expense at nil at 31 December.
- **The lock keeps its teeth.** A trading entry into a locked period is refused by the service *and* by the
  trigger, and the negative control proves the trigger is what refuses: replaced by a permissive function,
  the same trading entry posts; rolled back, it is refused again.
- **A transferred period can be read two ways and both are right**: its income statement still shows what it
  traded, its balance sheet shows where the result went.
- **The service and the trigger must agree.** Two implementations of one rule can drift; `transfer_for` in
  `_find_period` and the predicate in the trigger are written to admit the same row, and the tests exercise
  both paths (service calls, and raw SQL in the harness).
- **Still open, named:** reopening a locked period (the answer is an adjusting entry, not a reopen), a
  closing entry that sweeps more than one period (a year is twelve periods, ADR-0025 §5), and any
  privileged override for backdated *trading*, which no epic has asked for and this one does not grant.
