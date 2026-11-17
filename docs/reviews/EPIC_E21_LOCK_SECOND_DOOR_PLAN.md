# EPIC E21 — The lock's second door: a correction may be recorded, never re-made

**Status: delivered** — see `EPIC_E21.md` for what shipped, ADR-0030 for the decision and
`evidence/finance/integration_locked_reversal.txt` for the raw proof. This document is kept as the gate as it was
approved; §1 is the finding as E20 produced it, before the fix.

**What this epic is.** E17 opened the period lock exactly one door — the transfer of a result — and said so in
writing. E20 found, while proving a date default, that there is a second door the lock should have had and
doesn't: **after a close, no entry in that month can ever be marked reversed.**

## 1. The finding (D-89, found by E20, fixed here)

Reversing an entry is two acts: post a mirrored entry in an open period, then record on the original that it
has been reversed. The second act is an `UPDATE` of a row inside the locked month:

```
fin.reverse_entry(original in January, 2026-02-01)
  → inserts the reversal (February, open)              ✓
  → posts it                                           ✓
  → UPDATE January's entry SET status='REVERSED' …     ✗ FIN-PERIOD-CLOSED
```

`fin.assert_period_open` refuses *every* row whose period is not `OPEN`, and its one door admits only a
`CLOSING` entry dated at the period end. So the correction path is dead for a closed month: the tenant can post
an adjusting entry, but the original keeps saying `POSTED` forever and nothing links the two. Every month that
is closed — which is every month a business reports on — becomes uncorrectable through the product's own
mechanism.

The telling detail is that the ledger's *other* guard already disagrees with this one.
`fin.guard_entry_immutable` — the trigger whose entire job is "a posted entry cannot be modified" — already
admits exactly this transition:

```sql
IF OLD.status = 'POSTED' AND NEW.status = 'REVERSED'
   AND NEW.entry_no = OLD.entry_no AND NEW.entry_date = OLD.entry_date
   AND NEW.period_id = OLD.period_id AND NEW.currency = OLD.currency
   AND NEW.fx_rate = OLD.fx_rate AND NEW.description = OLD.description
   AND NEW.reversed_by_id IS NOT NULL THEN RETURN NEW;
```

Two triggers, one transition: the guard says *this is not an edit*, the lock says *nothing may change here*.
The lock is wrong, and it is wrong in the way E17 already decided it was wrong once — **the lock stops the
trading from changing, not the bookkeeping from being recorded.**

## 2. The shape of the fix: two doors, one predicate, no duplication

| Trigger | Its rule | What it does about the reversal mark |
|---|---|---|
| `fin.guard_entry_immutable` (ADR-0004) | a posted entry cannot be edited | admits the metadata transition, and now demands the mark be **evidenced** (E21-2) |
| `fin.assert_period_open` (ADR-0026) | a locked period admits nothing that changes what it reported | admits the *same* metadata transition, and delegates the evidence to the guard |

Neither trigger re-states the other's rule. The lock compares only what belongs to the lock — every column
except `status`, `reversed_by_id` and the `version` counter — so a change to an amount (through the lines, which
are separately frozen), a date, a currency, a rate or a description is still refused, in a locked period, with
`FIN-PERIOD-CLOSED`.

## 3. What the mark must prove (E21-2)

`reversed_by_id` is a uuid. Nothing in the schema says it names anything in particular, so a caller could point
it at an arbitrary entry. From here on, a `POSTED → REVERSED` mark is admitted only when the entry it names
exists **in the same tenant**, is a `REVERSAL`, is `POSTED`, and carries `reversal_of_id` pointing back at the
entry being marked. The refusal reuses `FIN-ENTRY-IMMUTABLE` with a message that says what is missing, because
an unevidenced mark *is* an attempt to edit a posted entry into a lie.

This check lives in the guard, not in the lock, so it holds in **every** period: the lock's door simply
inherits it. The product's own path already satisfies it — `reverse_entry` posts the reversal before it marks
— so nothing in the service changes.

## 4. What the proof must show

| Property | How it is asserted |
|---|---|
| **the reversal E20 had to file as a limitation now works** | after the close, `reverse_entry` on a January entry succeeds; the reversal lands in February; the January figures do not move |
| a closed month's reported figures do not change | the January balance sheet and trial balance read identically before and after the reversal; only February moves, by the mirrored amount |
| nothing else may change in a locked period | a description, an fx rate, an amount (via a posted line), an entry date or a period change still refused with `FIN-PERIOD-CLOSED` |
| the mark is refused when it is unevidenced | `reversed_by_id` null → refused; naming itself → refused; naming a `MANUAL` entry → refused; naming a *different* entry's reversal → refused; naming a reversal in another tenant → refused |
| the reversal *entry* still cannot enter the locked period | a `REVERSAL` dated inside the locked month is refused by the same lock |
| double reversal still refused | the service refuses a second reversal of an already-reversed entry |
| the door is load-bearing and one transition wide | `rls_finance_control.test.mjs` control D: with the function replaced by a permissive one an unevidenced/tampered update succeeds, and with the real function every near-miss is refused |

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E21-1** | Is the reversal mark admitted into a locked period? | **Yes.** It records a fact about an entry; it changes no amount, date, rate or description. Refusing it made every closed month uncorrectable. |
| **E21-2** | Must the mark be evidenced? | **Yes**, in `fin.guard_entry_immutable`, for every period: it must name a posted `REVERSAL` of this entry in this tenant. |
| **E21-3** | Where does the predicate live? | Split by ownership: the lock compares the columns the lock cares about; the guard owns the transition and the evidence. No duplication, and no trigger re-states another's rule. |
| **E21-4** | What about `version`? | Ignored by the lock's comparison — a counter is not data — and incremented as before. |
| **E21-5** | Does the service change? | **No.** `reverse_entry` already posts the reversal before marking; the fix is entirely in the database, which is where the refusal was. |
| **E21-6** | Error codes | No new code: an unevidenced mark is `FIN-ENTRY-IMMUTABLE`, a tampered or late write into a locked period is `FIN-PERIOD-CLOSED`. |
| **E21-7** | Scope | `sql/102_lock_second_door.sql`, migration `0016`, the RLS harness in both directions, integration tests, ADR-0030. No table, no column, no index, no route, no permission. |

## 6. Non-goals, named

A **reopen** (un-closing a period) — still absent by design, ADR-0026 §4: the correction is a new entry, not a
rewritten month. Restating a locked period's statements. A superseding-entry chain (marking the *reversal* as
superseded): the reversal of a reversal is refused by the service, and an adjusting entry is the answer.
