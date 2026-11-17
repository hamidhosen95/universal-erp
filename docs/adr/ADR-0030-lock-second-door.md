# ADR-0030 — The period lock's second door: a correction is recorded, never re-made

**Status:** accepted (epic E21). **Amends:** ADR-0026 (the period lock's one door — now two). **Extends:**
ADR-0004 (the immutable ledger and the reversal discipline), ADR-0029 (the business day, which is what
made the defect visible). **Supersedes:** nothing.

## Context

Reversing an entry is two acts:

1. **post** the mirrored entry, in the period the correction belongs to;
2. **record** on the original that it has been reversed (`status = 'REVERSED'`, `reversed_by_id = …`).

The second act is an `UPDATE` of a row that sits inside the period being closed. E17 opened the lock exactly
one door — the transfer of a result — and wrote down that everything else stays refused. So the second act was
refused:

```
fin.reverse_entry(original in January, dated 2026-02-01)
  → inserts the reversal in February (open)                        ✓
  → posts it                                                       ✓
  → UPDATE January's entry SET status='REVERSED', reversed_by_id=…  ✗ FIN-PERIOD-CLOSED
```

That is defect **D-89**, found by E20 while proving a date default, and it made **every closed month
uncorrectable through the product's own mechanism**: a tenant could post an adjusting entry, but the original
said `POSTED` forever and nothing linked the two. Since a business closes every month it reports on, the
correction path was dead where it was most needed.

What made the fix obvious rather than clever is that the ledger's *other* guard already disagreed with the
lock. `fin.guard_entry_immutable` — the trigger whose whole job is "a posted entry cannot be modified" —
already admits exactly this transition, comparing number, date, period, currency, rate and description and
requiring `reversed_by_id` to be set. Two triggers, one transition: the guard says *this is not an edit*, the
lock said *nothing may change here*. The guard is right, and the lock was wrong in precisely the way E17 had
already ruled on once: **the lock stops the trading from changing, not the bookkeeping from being recorded.**

## Decision

### 1. The lock gains a second door, and it is metadata-only

`fin.assert_period_open` admits an `UPDATE` inside a period that is not `OPEN` when **all** of these hold:

- `OLD.status = 'POSTED'` and `NEW.status = 'REVERSED'`;
- `reversed_by_id` is set;
- and every column that carries meaning is **identical**: tenant, number, date, period, currency, fx rate,
  description, source type, source id, closing target, reversal target, idempotency key, correlation id,
  posting instant and posting actor, creation instant.

`version` is deliberately not compared: a counter is not data. Nothing about an amount can move through the
door — the lines are frozen separately by `fin.guard_line_immutable` — and a `REVERSAL` entry still cannot be
*posted* into a locked period: the door is on the recording, not on the reversal itself.

### 2. The two triggers split the rule by ownership, and neither leans on the other

| Trigger | Its rule | Its part in the reversal transition |
|---|---|---|
| `fin.guard_entry_immutable` | a posted entry cannot be edited | owns the transition, and demands the mark be **evidenced** |
| `fin.assert_period_open` | a locked period admits nothing that changes what it reported | admits the same transition, and leaves the evidence to the guard |

The lock is proven load-bearing **without** the guard: `rls_finance_control.test.mjs` control E replaces the
guard with a permissive function and shows the lock still admits the mark, and still refuses a mark that
rewrites the description. Two triggers, two rules, no duplication.

### 3. A mark must prove itself

`reversed_by_id` is a uuid, and nothing in the schema said it named anything. From here on a
`POSTED → REVERSED` mark is admitted only when the entry it names exists **in the same tenant**, is a
`REVERSAL`, is `POSTED`, and carries `reversal_of_id` pointing back at the entry being marked. The refusal is
`FIN-ENTRY-IMMUTABLE` with a message that says what is missing — an unevidenced mark is an attempt to edit a
posted entry into a lie.

This lives in the guard, so it holds in **every** period, not only in locked ones. The product's own path
already satisfied it (`service.reverse_entry` posts the reversal before it marks), so no service code changed.

## Consequences

- **A closed month can be corrected through the product again.** The reversal lands in the open period; the
  closed month's reported figures do not move (asserted, not assumed: the balance sheet as at the period end is
  compared before and after); the pair nets to zero over both months; and the original finally says what
  happened to it.
- **The lock keeps its meaning.** Nothing that the period reported can change: no amount, date, rate,
  currency, description or period. A reversal cannot be posted into a locked month. There is still no reopen.
- **Two triggers agree.** The contradiction E21 found — one guard calling the transition an edit, the other
  calling it a change — cannot recur silently: the negative controls now exercise them independently.
- **A downgrade restores the defect.** `0016` refuses to downgrade without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`
  and says so in the error: reversals recorded against closed months stay in the ledger and would become
  unrecordable again.
- **Still open, named:** reopen (absent by design), a superseding chain for a reversal of a reversal (the
  service refuses it; an adjusting entry is the answer), and the rest of the defect register.
