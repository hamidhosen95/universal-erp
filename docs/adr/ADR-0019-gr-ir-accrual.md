# ADR-0019 — Goods received, not invoiced: a perpetual GR/IR accrual, proven from the documents

| Status | ACCEPTED | Date | 15 Nov 2026 | Related | ADR-0002, ADR-0004, ADR-0005, ADR-0008, ADR-0013, ADR-0014, ADR-0018 |
|---|---|---|---|---|---|

## Context

E08 recorded a delivery as a **quantity** and posted nothing. The decision was deliberate (E08-8) and
its consequence was recorded as defect **D-55**:

> A supplier delivers goods on 28 November. They are on the dock, the order knows they arrived, and
> matching will accept the bill when it comes. The balance sheet on 30 November shows **nothing**.
> The expense appears in December, when a clerk keys the invoice in, and November's profit is
> overstated by the value of everything on the dock.

E08 refused the accrual for a reason worth keeping: *an accrual nobody reconciles is worse than a
stated gap*, because a stale balance is invisible. This ADR records the decision to close D-55 by
building the reconciliation **first**, and making it the condition under which the accrual exists.

The merged plan (`docs/reviews/EPIC_E09_GRIR_PLAN.md`) chose **Option A — perpetual accrual** over a
period-end sweep (cheaper, but only right on one day a month) and over full inventory valuation
(right, but impossible before an item master exists). It named eight decisions; the delivery record
answers all eight against the built code.

## Decision

**A delivery posts a journal, and the bill reverses it.**

```
at receipt     DR  the order line's own account      (expense or asset — the buyer's choice)
               CR  the tenant's GR/IR account        (a liability: received, not invoiced)

at bill        DR  the tenant's GR/IR account        (the accrual clears, for the quantity billed)
               CR  the supplier control account      (the bill creates the payable)
```

Five properties make that safe:

1. **The declaration is the tenant's.** One row in `prc.control_account`, guarded like
   `fin.ar_control`: an active, postable `LIABILITY` account that is **not** the supplier control
   account. No declaration, no accrual — and the settings route, the close checklist and the
   delivery record all say so rather than implying a balance exists.
2. **The value is the order's, never the receiver's.** `quantity × the agreed unit price`, per line,
   rounded at four decimals. A receiver does not negotiate, and E08's matching already holds the
   bill to the same number — which is why there is no price variance to account for.
3. **A receipt is accrued or it is not.** `prc.assert_receipt_accrued()` refuses a receipt without an
   entry when an account is declared, and an entry when one is not. A half-accrued delivery is D-55
   again, silently.
4. **The leg is proven, not asserted.** `prc.assert_grir_leg()` recomputes the expected movement from
   the documents — the receipt lines for a receipt, the match rows for a bill — and refuses any
   difference above 0.00005. It fires **when an entry is posted**, because that is the moment the
   arithmetic is final; a draft may still be edited. A service bug, a hand-written journal or a
   direct edit is caught by the database with the service bypassed. **This is the whole reason the
   accrual can be trusted.**
5. **The close compares, and never demands zero.** `CLOSE_STEPS` gains `GRIR_RECONCILED`, which
   checks the ledger balance against the valued open schedule as at the period end. An open balance
   is *correct*: goods received and not yet invoiced is exactly what the account is for. Blocking on
   it would push a tenant to postpone a receipt at month end — the behaviour an accrual exists to
   expose. When nothing is declared the step records `SKIPPED` with a reason, because "not checked"
   and "checked, fine" are different facts.

## Alternatives considered

| Alternative | Why it was rejected |
|---|---|
| **Period-end sweep** (one accrual entry per period, reversed next period) | Only right on the day it runs, and the estimate is a person's opinion. The month it is forgotten is the month the balance sheet is wrong — the failure mode it was bought to prevent |
| **Inventory valuation** (DR stock / CR GR/IR at receipt) | Correct destination, wrong next step: it needs an item master, a unit of measure, a warehouse and a valuation method, none of which exist (E08-3), and it changes what a purchase order line *means* |
| **A single "goods received" suspense account** per receipt, cleared line by line | A second clearing step for no benefit: the order line already names the account the expense belongs to |
| **Accrue at period end only for what is unbilled, with no per-receipt journal** | No drill-down from the balance to the document, so an auditor cannot tie a number to a delivery — which is the whole content of "reconciled" |
| **Tolerate a price variance in the accrual** | There is no variance to tolerate: E08's matching is exact, so a differing price never becomes a bill |
| **Let a manual journal touch the account** | Then the account stops being the dock and becomes another place to park an adjustment, and the reconciliation becomes an argument |
| **Demand a zero GR/IR balance before a period can close** | Would make month-end receipts the tenant's problem rather than the report's, and push exactly the behaviour the accrual is meant to reveal |
| **Back-fill accruals for tenants that already have receipts** | Impossible to do honestly: the goods arrived in a closed period, and posting an accrual into a closed period is what the period lock exists to prevent (**D-61**) |

## Consequences

**What becomes true.** The expense is recognised in the period the goods arrived, not the period the
invoice was keyed. The balance sheet carries a named, guarded, drillable liability for goods on the
dock. The bill no longer recognises the cost a second time — it moves the obligation from *received*
to *invoiced*.

**What it costs.** One journal per delivery. A tenant taking 40 deliveries a day gets 40 entries a
day; nothing aggregates them, and aggregating would be wrong while two lines on one delivery can go
to two different accounts. Every receipt's value must be right at the moment it is posted, because a
correction is now a *second* journal (an opposite receipt), not an edit — and a reversal of the
accrual entry itself is refused by the leg proof, deliberately.

**What it does not close.** `D-55` closes **for a tenant that declares the account** — not in
general. Stock, valuation, landed cost, FX revaluation, tolerances and an amendment path all remain
out of scope, and an accrual that will never reverse (a supplier who never invoices) is **reported**
in the open schedule for as long as it stands rather than written off: that is **D-60**, and writing
it off is a decision nobody has made. *[E24, 18 November 2026: the decision has now been made — see
**ADR-0033**. The default described here is still the default; the write-off is a deliberate, dated, named
act, and this paragraph stands as the record of what E09 chose not to build.]*

**What changes for the ledger.** `fin.journal_entry` gains an `AFTER UPDATE` trigger from the `prc`
schema — the first time procurement guards a finance table other than `fin.ap_document` (E08). It
returns immediately for every entry that does not touch the declared account or is not being posted.

## Compliance

- **ADR-0002 (SQL is the source of truth):** the invariants are triggers in `97_gr_ir.sql`; the
  Python computes the same numbers so that a legitimate flow never trips them.
- **ADR-0004 (one posting path):** the accrual is an ordinary journal through
  `ledger._post_in_session` — same balance guard, same period lock, same immutability.
- **ADR-0005 (no binary floating point for money):** `Decimal` in Python, `numeric(20,4)` in SQL,
  per-line rounding, a 0.00005 tolerance on the leg comparison and nothing looser.
- **ADR-0008 (AI drafts, humans decide):** `procurement.settings.manage` — choosing the account a
  liability is parked in — is human-only. Reading whether a tenant accrues is not.
- **ADR-0013 (control limits are the tenant's):** no accrual account ships; the absence is reported.
- **ADR-0014 (drift guard):** `prc.control_account` is in the ORM and the drift test, and the test
  now reads `ADD COLUMN` statements so a later epic's column cannot drift unseen.
- **ADR-0018 (procurement slice 1):** this ADR amends its E08-8 decision — a receipt now posts —
  and leaves the rest of slice 1 untouched.
