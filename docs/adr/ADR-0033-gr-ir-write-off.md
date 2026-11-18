# ADR-0033 — An accrual that will never reverse is released on the record

**Status:** accepted (epic E24). **Extends:** ADR-0019 (the GR/IR accrual), ADR-0012 (a decision is a row with a
person on it), ADR-0029 (the tenant's business day). **Amends:** ADR-0019 §"nothing is written off" — that
sentence is superseded by §Decision 1 below, not deleted: the default it describes is still the default.
**Supersedes:** nothing.

## Context

E09 built the GR/IR accrual and wrote its edge into the schema's own header, in the same paragraph as the rules it
did enforce:

> Nothing is written off: an accrual that will never reverse stays in the open schedule for as long as it stands
> (defect **D-60**) rather than disappearing into an adjustment nobody decided.

That was the right default and it was not a complete product. A receipt that will never be invoiced — the supplier
waived it, the goods were scrapped after acceptance, the order was over-delivered once and never billed — leaves a
credit on `2100` standing for ever. The schedule keeps valuing it, the reconciliation keeps tying (nothing is
*wrong*, which is why no test failed), and the balance sheet carries a liability the business does not owe. The
close cannot fail it, because a GR/IR difference is only a difference *against* the ledger, and the ledger agrees.

The remedies that existed before this epic were all denials of the receipt:

* a **correction receipt** of −100 units. This clears the accrual and, in the same act, says the goods were never
  delivered: `received_quantity` falls to zero. The dock happened; the ledger now says it did not.
* a **matched bill** for zero. `invoice_match` carries a quantity, not a price, and a zero-quantity match bills
  nothing.
* a **manual journal** against `2100`. This is an adjustment nobody decided, and `prc.assert_grir_leg` refuses it
  — the guard was written precisely to stop that.

So the product had a state it could describe and no honest way out of it. D-60 was filed as "a decision about who
may write off" and left. This epic makes the decision.

## Decision

**1. A write-off is a row, and the row is the document.** `prc.gr_ir_write_off` carries the order line, the
quantity, the price, the amount, the accounting date, a reason of 8–500 characters, the journal that carries it,
and the person who decided. The row is what makes the decision auditable; the journal is what makes it accounting.

**2. It is the accrual reversed, not income.** **DR the declared GR/IR account, CR the order line's own account**,
for `quantity × the order's unit price`. Nothing is earned by cancelling a debt that was never real: an accrual
that credited nothing must debit nothing when it goes. This is the one place where a "write-off" in this product
is *not* a profit-and-loss credit, and the guard enforces the direction, not merely the amount.

**3. The price is the order's.** The row must value the line at exactly `prc.purchase_order_line.unit_price`. A
write-off at a different price is not a reversal of the accrual, it is a restatement of it.

**4. The bound is `received − billed − already written off`.** The guard recomputes what is outstanding and
counts what was released before, including releases dated *later* than the row being inserted — a backdated
write-off must not release the same units twice. Over-releasing is `PROC-GRIR-WRITE-OFF-OVER`, refused by the
database with the service bypassed.

**5. The journal is proved twice.** An immediate `BEFORE INSERT` guard proves everything the row alone can prove
(line, tenant, price, amount, bound) so a wrong write-off fails where it is written. A **deferrable constraint
trigger** proves the journal at commit, when the entry it names has been posted — the service legitimately writes
the row while the entry is still a draft and posts it in the same transaction. Both must pass; neither is a
formality. `prc.gr_ir_expected` gains the write-off as a third kind of document, so `prc.assert_grir_leg` (E09)
stops refusing the very entry that clears the account it protects.

**6. A write-off is history.** `app_rw` holds `SELECT, INSERT` and nothing else; the table is `FORCE ROW LEVEL
SECURITY`; an `UPDATE`, a `DELETE` and a `TRUNCATE` are refused by trigger even for a session that has the grant.
There is no edit path, by privilege or by code.

**7. It obeys the period lock and the tenant's day.** It is a posting, so a date in a closed month is
`FIN-PERIOD-CLOSED`; the date defaults to the tenant's business day (ADR-0029), not the server's.

**8. The schedule subtracts it, at the date the schedule names.** `prc.gr_ir_written_off(line, as_of)` counts
releases on or before the date the schedule is drawn at, so a November schedule is not moved by a December
decision (E22/ADR-0031). The line stays visible with `written_off` printed next to `received` and `billed`: a
schedule that silently lost 20 units would look exactly like one where 20 units were never received.

**9. A machine may not do it.** `procurement.gr_ir.write_off` is human-only (ADR-0008). An AI may read the
schedule, the reconciliation and the write-off list; it may not release a liability from the balance sheet.

## Consequences

* D-60 is closed: a stranded accrual can be released, with a name, a reason, a date and a journal, and the
  reconciliation ties afterwards **because both halves moved** — 12,000 released is 12,000 less accrued and
  12,000 less owed.
* The GR/IR control gets sharper, not looser: an entry that touches `2100` still has to be a document (E09), and
  a write-off is one of exactly three kinds — a receipt, a bill, a write-off.
* The close's `GRIR_RECONCILED` step needed no change. That is the point: the release is part of the accrual's own
  vocabulary, so the step that reconciles the accrual still reconciles it.
* A tenant that never declares a GR/IR account is unaffected: nothing is accrued, so nothing can be released
  (`PROC-GRIR-NOT-DECLARED`).
* **A wrong write-off cannot be undone** — see D-92. The row is immutable and its entry may not be reversed by
  `prc.assert_grir_leg`, by the same rule that refuses the reversal of any accrual entry. The follow-up is a
  *restore* (a signed write-off that puts the accrual back, bounded by what was released), and it is named rather
  than half-built.

## Alternatives

**A quantity column on `prc.purchase_order_line`.** Cheapest, and it loses the decision: no who, no when, no why,
no journal, and an "outstanding" figure that no report can explain. ADR-0012's rule — a decision is a row with a
person on it — is the reason this product has `prc.control_account` rather than a setting.

**Credit the expense account (or a write-off income account) instead of reversing the accrual.** This is what most
ERPs do, and it is defensible there: the accrual was expensed, so cancelling it should release the expense. Here
it would put a credit into `5000` with no cost behind it and a debit into `2100` that no document explains. If the
receipt was real and the *expense* was wrong, the correction receipt is the right instrument. The write-off answers
a narrower question — *this liability will never be invoiced* — and the reversal is the only entry that says
exactly that.

**An approval threshold on top (maker ≠ checker).** Right for a large release, and it needs a policy decision this
epic cannot make on the owner's behalf: at what amount, and who counts as a checker in a tenant with three users.
The permission is human-only and audited today; the threshold is named as the follow-up in `docs/DEFECT_REGISTER.md`
(filed as **D-93**: who may release above an amount).

**Automatic aging write-off (release anything older than N days).** A job that frees money without a person is the
thing ADR-0008 exists to prevent. The schedule prints the aging; the decision stays with someone.

**Make `fin.reverse` able to reverse a write-off.** It would restore the ledger and leave the row saying the units
were released — a control that reports a difference it created itself. Refused deliberately; see D-92.
